"""A CSV file as Arrow record batches of text, read from a declared dialect.

The dialect is RFC 4180 section 2 (a quoted field, a doubled quote inside it). The parse options
are those of the Arrow CSV documentation (https://arrow.apache.org/docs/python/csv.html), and the
order of work is the one of ``io/csv_framer.py``: find record ends first, then parse the framed
bytes.

The library is never handed a stream, because of two behaviors observed on pyarrow 14.0.2,
24.0.0 and 26.0.1: a quoted CRLF that a block boundary splits between the CR and the LF comes
back as CR only, and the bytes EF BB BF are dropped at the start of any input, not only of a
file. So the reader cuts the decoded bytes at a record end and parses each piece from memory, in
one block, behind one line feed.

A piece is verified by an end marker parsed after it: the marker comes back as a record of its
own only when the piece did not end inside a quoted field, so the library's tokenizer decides.
"""

from __future__ import annotations

import codecs
import contextlib
import io
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, BinaryIO, NamedTuple

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.fileaccess import FileHandle
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.fileaccess.adapters import serial as serial_adapter
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_framer
from decoy_engine.io.bounded_reader import CsvMalformed, CsvRecordExceedsMaxRowBytes
from decoy_engine.io.source_refusals import source_refusal

MAX_COLUMNS = 4096
DEFAULT_BLOCK_BYTES = 16 * 1024 * 1024

# Prefix sizes of the header pass; the block size is the last one.
_HEADER_BYTES = (1 << 16, 1 << 20)
_BOM = b"\xef\xbb\xbf"
# Control bytes outside the delimiter domain, so no file's dialect can produce the marker.
_MARK = "\x1e\x1f\x1e\x1f\x1e\x1f\x1e\x1f"
_MARK_LINE = b"\n" + _MARK.encode() + b"\n"
# The codec of a declared file name, by its lower-cased suffix.
_CODECS = (
    *((suffix, "tar") for suffix in (".tar", ".tar.gz", ".tar.bz2", ".tar.xz")),
    (".gz", "gzip"),
    (".bz2", "bz2"),
    (".zip", "zip"),
    (".xz", "xz"),
    (".zst", "zstd"),
)
_LONE_CR = re.compile(rb"\r(?!\n)")


@dataclass(frozen=True)
class CsvTextRead:
    """What to read. Every field is declared by the caller; nothing is taken from cells."""

    delimiter: str
    column_names: tuple[str, ...] | None
    null_values: tuple[str, ...]
    columns: tuple[str, ...] | None = None
    codec: str | None = None
    block_bytes: int = DEFAULT_BLOCK_BYTES

    def __post_init__(self) -> None:
        d = self.delimiter
        if len(d) != 1 or d == '"' or not (d == "\t" or " " <= d <= "~"):
            raise ValueError("the delimiter is one printable ASCII character or a tab, not a quote")
        if self.block_bytes < 4:
            raise ValueError("block_bytes must be at least 4")
        if self.codec not in (None, *(codec for _, codec in _CODECS)):
            raise ValueError("unknown codec")


def csv_codec(path: str | os.PathLike[str]) -> str | None:
    """The codec a declared file name asks for, or None."""
    name = os.fspath(path).lower()
    return next((codec for suffix, codec in _CODECS if name.endswith(suffix)), None)


class _Piece(NamedTuple):
    """A verified piece: its rows, how many records it holds and its first bad one, if any."""

    rows: pa.Table
    records: int
    bad: tuple[int, int] | None  # (record number in the piece, its field count)


class _Scan:
    """The decoded stream of one open, with the byte checks the library has no option for, kept
    across reads: a NUL byte, a carriage return that no line feed follows and, when
    `blank_delimiter` is given, a line of only spaces and tabs."""

    def __init__(
        self,
        handle: FileHandle,
        stream: BinaryIO,
        table: str,
        decoder_failure: Callable[[Exception], bool] | None,
        blank_delimiter: str | None = None,
    ) -> None:
        self._handle = handle
        self.display = handle.display
        self._stream = stream
        self._decoder_failure = decoder_failure
        self._table = table
        self._first = True
        self._decoder = codecs.getincrementaldecoder("utf-8")()
        self.eof = False
        self._held_cr = False
        self._blank = None if blank_delimiter is None else _BlankLines(blank_delimiter)

    def read(self, size: int) -> bytes:
        """`size` bytes, or what is left of the file, checked. A file BOM is not counted."""
        data = self._fill(size)
        if self._first:
            self._first = False
            if data.startswith(_BOM):
                data = data[len(_BOM) :] + self._fill(len(_BOM))
        self._decoder.decode(data, self.eof)  # raises UnicodeDecodeError, a decoder failure
        self._check(data)
        return data

    def _fill(self, size: int) -> bytes:
        parts: list[bytes] = []
        missing = size
        while missing:
            piece = serial_adapter.read_piece(
                self._handle, self._stream, missing, decoder_passthrough=self._decoder_failure
            )
            if not piece:
                self.eof = True
                break
            parts.append(piece)
            missing -= len(piece)
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def _check(self, data: bytes) -> None:
        if b"\x00" in data:
            raise source_refusal(
                reasons.config.SOURCE_FILE_NUL_BYTE,
                self._table,
                "contains a NUL byte, which is not valid in a text delimited file",
            )
        # A trailing CR waits for the next read; at the end of the file it is lone.
        lone = self._held_cr and not data.startswith(b"\n")
        self._held_cr = data.endswith(b"\r")
        if b"\r" in data:
            lone = lone or bool(_LONE_CR.search(data, 0, len(data) - self._held_cr))
        if lone or (self._held_cr and self.eof):
            raise source_refusal(
                reasons.config.SOURCE_FILE_LONE_CR,
                self._table,
                "contains a lone carriage return (only LF and CRLF line endings are supported)",
            )
        if self._blank is not None and self._blank.found(data, self.eof):
            raise CsvMalformed(table=self._table, cause="whitespace_line")


class _BlankLines:
    """A physical line made only of spaces and tabs, at any split of the file into reads. A space
    or tab that is the delimiter separates fields, so such a line is a field-count matter."""

    def __init__(self, delimiter: str) -> None:
        self._space = bytes(byte for byte in b" \t" if byte != ord(delimiter))
        one = b"[" + re.escape(self._space) + b"]"
        self._head = re.compile(b"(" + one + rb"*)\r?\n")
        self._inner = re.compile(rb"\n" + one + rb"+\r?\n")
        self._held: int | None = 0  # blank bytes so far of the line in progress; None if not blank

    def found(self, data: bytes, eof: bool) -> bool:
        head = self._head.match(data)
        if head and self._held is not None and self._held + len(head.group(1)):
            return True
        if self._inner.search(data):
            return True
        end = data.rfind(b"\n")
        tail = data[end + 1 :].removesuffix(b"\r")  # the CR waits for its LF
        if tail.strip(self._space):
            self._held = None
        elif end >= 0:
            self._held = len(tail)
        elif self._held is not None:
            self._held += len(tail)
        return eof and bool(self._held)


def _last_line_feed(buf: bytes, parity: int, end: int) -> int:
    """The last line feed before `end` that an even (0) or odd (1) count of quotes precedes."""
    current = buf.count(b'"', 0, end) % 2
    while True:
        quote = buf.rfind(b'"', 0, end)
        if current == parity:
            found = buf.rfind(b"\n", quote + 1, end)
            if found >= 0:
                return found
        if quote < 0:
            return -1
        end = quote
        current ^= 1


def _proposed_cuts(buf: bytes) -> Iterator[int]:
    """Line feeds to try as the end of the last whole record, most likely first. A file quoted as
    RFC 4180 describes needs only the first."""
    even = _last_line_feed(buf, 0, len(buf))
    if even >= 0:
        yield even
    odd = _last_line_feed(buf, 1, len(buf))
    if odd >= 0:
        yield odd
    for parity, end in ((0, even), (1, odd)):
        if end >= 0:
            found = _last_line_feed(buf, parity, end)
            if found >= 0:
                yield found


def _exact_cut(buf: bytes, delimiter: str) -> int:
    """The line feed that ends the last whole record of `buf`, found by the record framer (a quote
    opens a field only at field start). `buf` starts at a record start. -1 when it holds none."""
    # The framer takes a leading U+FEFF for a file BOM, so it is given a line feed first.
    lead = 1 if buf.startswith(_BOM) else 0
    end = -lead
    try:
        for record in csv_framer.iter_csv_records(
            io.BytesIO(b"\n" + buf if lead else buf),
            max_record_bytes=len(buf) + 1,
            delimiter=delimiter,
        ):
            if not record.endswith(b"\n"):
                break
            end += len(record)
    except csv_framer.CsvUnterminatedQuote:
        pass  # the whole records before the open quote are the answer
    return end - 1 if end > 0 else -1


def _cut_ends(buf: bytes, delimiter: str) -> Iterator[int]:
    """Where to try ending a piece of `buf`: the proposals, then the framer's answer."""
    for cut in _proposed_cuts(buf):
        yield cut + 1
    cut = _exact_cut(buf, delimiter)
    if cut >= 0:
        yield cut + 1


class _Parser:
    """The parses of one read."""

    def __init__(self, read: CsvTextRead, table: str, pool: pa.MemoryPool | None, display: str):
        self._delimiter = read.delimiter
        self._table = table
        self._pool = pool
        self._display = display

    def parse(
        self, piece: bytes, columns: arrow_adapter.CsvTextColumns
    ) -> tuple[pa.Table, list[tuple[int, int, bool]]]:
        """`piece` as rows, and (record number, field count, is the marker) of each record the
        library skipped for its field count. The leading line feed keeps a U+FEFF that starts the
        piece from being dropped as a file BOM."""
        skipped: list[tuple[int, int, bool]] = []

        def skip(row: Any) -> str:
            skipped.append((row.number, row.actual_columns, row.text == _MARK))
            return "skip"

        handle = MemoryHandle(b"".join((b"\n", piece, _MARK_LINE)), self._display)
        parsed = None
        try:
            parsed = arrow_adapter.read_csv_text_piece(
                handle,
                delimiter=self._delimiter,
                columns=columns,
                on_invalid_row=skip,
                memory_pool=self._pool,
            )
        except (pa.ArrowInvalid, pa.ArrowKeyError):
            pass  # the library's text can quote a cell
        if parsed is None:
            raise CsvMalformed(table=self._table, cause="parse_error")
        if any(field.type != pa.string() for field in parsed.schema):
            raise AssertionError("a parsed CSV piece holds a field that is not string")
        return parsed, skipped

    def width(self, piece: bytes) -> int:
        """The field count of the first record, with one column declared so that a very wide
        record costs nothing per column."""
        _, skipped = self.parse(piece, arrow_adapter.csv_text_columns(["0"], (), None))
        return skipped[0][1] if skipped and skipped[0][0] == 1 else 1

    def verify(self, piece: bytes, columns: arrow_adapter.CsvTextColumns) -> _Piece | None:
        """The rows of `piece`, or None when it does not end between two records."""
        parsed, skipped = self.parse(piece, columns)
        parsed = parsed.combine_chunks()
        records = parsed.num_rows + len(skipped)
        if len(columns.names) == 1:
            # Every line has one field, so the marker comes back as the last row.
            last = parsed.num_rows - 1
            if last < 0 or parsed.column(0)[last].as_py() != _MARK:
                return None
            bad = skipped[0][:2] if skipped else None
            return _Piece(parsed.slice(0, last), records - 1, bad)
        marks = [c for c in skipped if c[2] and c[1] == 1]
        if not marks or marks[-1][0] != records:
            return None
        others = [c for c in skipped if c is not marks[-1]]
        return _Piece(parsed, records - 1, others[0][:2] if others else None)


def _positions(width: int) -> list[str]:
    """The names the library is given: written names never reach a library option."""
    return [str(index) for index in range(width)]


def _ruled_names(written: list[str], table: str) -> list[str]:
    """Blank and repeated header cells renamed as pandas names them (`mangle_dupe_cols`): a blank
    name at position i is `Unnamed: i`, the k-th repeat of a name is `name.k`. A made name equal to
    another column's name is refused."""
    given = set(written)
    names: list[str] = []
    seen: dict[str, int] = {}
    renumbered: list[str] = []
    for index, name in enumerate(written):
        if not name:
            name = f"Unnamed: {index}"
            # pandas numbers the unnamed cells last, so a clash here has no one answer.
            if name in given:
                raise CsvMalformed(table=table, cause="header_collision")
        repeats = seen.get(name, 0)
        seen[name] = repeats + 1
        if repeats:
            name = f"{name}.{repeats}"
            renumbered.append(name)
        names.append(name)
    if len(set(names)) != len(names) or any(name in given for name in renumbered):
        raise CsvMalformed(table=table, cause="header_collision")
    return names


def _positions_of(names: list[str], columns: tuple[str, ...]) -> list[int]:
    """Where the projected `columns` stand in `names`. The errors quote no name."""
    if not columns or len(set(columns)) != len(columns):
        raise ValueError("a projection names at least one column, each once")
    index = {name: position for position, name in reversed(list(enumerate(names)))}
    if any(column not in index for column in columns):
        raise ValueError("a projected column is not in the file")
    return [index[column] for column in columns]


def _check_width(width: int, table: str) -> None:
    if width > MAX_COLUMNS:
        raise source_refusal(
            reasons.config.SOURCE_FILE_COLUMN_LIMIT,
            table,
            f"has {width} columns; at most {MAX_COLUMNS} can be read",
        )


@contextlib.contextmanager
def _scanning(
    open_handle: Callable[[], FileHandle],
    read: CsvTextRead,
    table: str,
    decoder_failure: Callable[[Exception], bool] | None,
    blank_delimiter: str | None = None,
) -> Iterator[_Scan]:
    """One open of the file, its decoded stream closed on every exit."""
    with open_handle() as handle:
        stream = serial_adapter.decoded_stream(
            handle, read.codec, decoder_passthrough=decoder_failure
        )
        if stream is None:
            raise CsvMalformed(table=table, cause="archive_members")
        try:
            yield _Scan(handle, stream, table, decoder_failure, blank_delimiter)
        finally:
            stream.close()


def _header_names(
    open_handle: Callable[[], FileHandle],
    read: CsvTextRead,
    table: str,
    decoder_failure: Callable[[Exception], bool] | None,
    memory_pool: pa.MemoryPool | None,
) -> list[str]:
    """The written names of the first record, read from a prefix of the file."""
    sizes = [size for size in _HEADER_BYTES if size < read.block_bytes]
    # One byte past a block: a header of exactly a block and no line feed is then at the end.
    sizes.append(read.block_bytes + 1)
    for size in sizes:
        with _scanning(open_handle, read, table, decoder_failure) as scan:
            parser = _Parser(read, table, memory_pool, scan.display)
            prefix = scan.read(size)
            while found := _header_record(prefix, scan.eof, read, parser, table):
                record, end = found
                if record is not None:
                    return record
                if scan.eof:
                    raise CsvMalformed(table=table, cause="no_record")
                if size != sizes[-1]:
                    break  # only blank lines so far: the next size is tried
                prefix = prefix[end:]
                prefix += scan.read(size - len(prefix))
            if scan.eof:
                raise CsvMalformed(table=table, cause="unterminated_quote")
    raise CsvRecordExceedsMaxRowBytes(table=table, max_row_bytes=read.block_bytes)


def _header_record(
    prefix: bytes, eof: bool, read: CsvTextRead, parser: _Parser, table: str
) -> tuple[list[str] | None, int] | None:
    """(names of the first record, bytes consumed) of `prefix`; the names are None when those
    bytes hold blank lines only. None when `prefix` holds no whole record."""
    for end in [len(prefix)] if eof else _cut_ends(prefix, read.delimiter):
        piece = prefix[:end]
        width = parser.width(piece)
        _check_width(width, table)
        got = parser.verify(piece, arrow_adapter.csv_text_columns(_positions(width), (), None))
        if got is None:
            continue
        if not got.rows.num_rows:
            return None, end
        return [column[0].as_py() or "" for column in got.rows.columns], end
    return None


def _pieces(
    scan: _Scan,
    parser: _Parser,
    columns: arrow_adapter.CsvTextColumns,
    read: CsvTextRead,
    table: str,
) -> Iterator[_Piece]:
    """The verified pieces of the whole file, in order. Only the last may hold no record."""
    buf = b""
    while True:
        buf += scan.read(read.block_bytes)
        if scan.eof:
            piece = parser.verify(buf, columns)
            if piece is None:
                raise CsvMalformed(table=table, cause="unterminated_quote")
            yield piece
            return
        for end in _cut_ends(buf, read.delimiter):
            piece = parser.verify(buf[:end], columns)
            if piece is not None:
                buf = buf[end:]
                yield piece
                break
        else:
            if len(buf) > 2 * read.block_bytes:
                raise CsvRecordExceedsMaxRowBytes(table=table, max_row_bytes=read.block_bytes)


class _Batcher:
    """Rows in, batches of exactly `size` rows out."""

    def __init__(self, size: int, names: list[str]) -> None:
        self._size = size
        self._names = names
        self._pending: list[pa.RecordBatch] = []
        self._held = 0
        self.total = 0

    def add(self, rows: pa.Table) -> Iterator[pa.RecordBatch]:
        if not rows.num_rows:
            return
        self.total += rows.num_rows
        self._held += rows.num_rows
        self._pending.extend(rows.to_batches())
        while self._held >= self._size:
            yield self._take(self._size)

    def rest(self) -> Iterator[pa.RecordBatch]:
        if not self.total:
            empty = [pa.array([], pa.string()) for _ in self._names]
            yield pa.RecordBatch.from_arrays(empty, names=self._names)
        elif self._held:
            yield self._take(self._held)

    def _take(self, count: int) -> pa.RecordBatch:
        parts: list[pa.RecordBatch] = []
        missing = count
        while missing:
            head = self._pending[0]
            if head.num_rows <= missing:
                parts.append(self._pending.pop(0))
                missing -= head.num_rows
            else:
                parts.append(head.slice(0, missing))
                self._pending[0] = head.slice(missing)
                missing = 0
        self._held -= count
        arrays = [
            parts[0].column(i)
            if len(parts) == 1
            else pa.concat_arrays([p.column(i) for p in parts])
            for i in range(len(self._names))
        ]
        return pa.RecordBatch.from_arrays(arrays, names=self._names)


def _check_header(
    rows: pa.Table, expected: list[str], null_values: tuple[str, ...], table: str
) -> None:
    """The first row of the data pass is the header the header pass read."""
    cells = [column[0].as_py() for column in rows.columns]
    for cell, name in zip(cells, expected, strict=True):
        if name not in null_values if cell is None else cell != name:
            raise CsvMalformed(table=table, cause="header_changed")


def _declared_names(
    open_handle: Callable[[], FileHandle],
    read: CsvTextRead,
    table: str,
    decoder_failure: Callable[[Exception], bool] | None,
    memory_pool: pa.MemoryPool | None,
) -> tuple[list[str], list[str]]:
    """Every column as (written name, ruled name); given names are both."""
    if read.column_names is None:
        written = _header_names(open_handle, read, table, decoder_failure, memory_pool)
        return written, _ruled_names(written, table)
    _check_width(len(read.column_names), table)
    return list(read.column_names), list(read.column_names)


def read_csv_names(
    open_handle: Callable[[], FileHandle],
    read: CsvTextRead,
    *,
    table: str,
    decoder_failure: Callable[[Exception], bool] | None = None,
) -> tuple[str, ...]:
    """Every column name of the file, in file order, after the name rule."""
    return tuple(_declared_names(open_handle, read, table, decoder_failure, None)[1])


def read_csv_text(
    open_handle: Callable[[], FileHandle],
    read: CsvTextRead,
    *,
    table: str,
    batch_rows: int,
    decoder_failure: Callable[[Exception], bool] | None = None,
    memory_pool: pa.MemoryPool | None = None,
) -> Iterator[pa.RecordBatch]:
    """The file's rows as batches of `batch_rows` rows of text, the last one shorter."""
    if batch_rows < 1:
        raise ValueError("batch_rows must be at least 1")
    headerless = read.column_names is not None
    written, names = _declared_names(open_handle, read, table, decoder_failure, memory_pool)
    picked = list(range(len(names)))
    include = None
    if read.columns is not None:
        picked = _positions_of(names, read.columns)
        include = [str(index) for index in picked]
    columns = arrow_adapter.csv_text_columns(_positions(len(written)), read.null_values, include)
    batcher = _Batcher(batch_rows, [names[index] for index in picked])
    blank = read.delimiter if len(written) == 1 else None
    with _scanning(open_handle, read, table, decoder_failure, blank) as scan:
        parser = _Parser(read, table, memory_pool, scan.display)
        records = 0
        header_due = not headerless
        for piece in _pieces(scan, parser, columns, read, table):
            if piece.bad is not None:
                row, fields = piece.bad
                declarer = "column_names" if headerless else "the header"
                raise source_refusal(
                    reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
                    table,
                    f"row {records + row} has {fields} fields "
                    f"but {declarer} declares {len(written)}",
                )
            records += piece.records
            rows = piece.rows
            if header_due and rows.num_rows:
                _check_header(rows, [written[i] for i in picked], read.null_values, table)
                rows = rows.slice(1)
                header_due = False
            yield from batcher.add(rows)
        if header_due:
            raise CsvMalformed(table=table, cause="header_changed")
        if headerless and not batcher.total:
            raise source_refusal(
                reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
                table,
                f"has no data rows to read against its {len(written)} declared column_names",
            )
        yield from batcher.rest()
