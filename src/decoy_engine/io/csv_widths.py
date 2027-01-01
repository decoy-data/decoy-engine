"""The width check of every pandas CSV read: each record has as many fields as the header.

pandas gives such a file no error to rely on. When the first record is wider than the header it
takes the first fields as row labels, so every value stands under the wrong name. It does not look
at the width of the first record of a block of rows, nor of any record when only some columns are
read. So this check counts the fields before pandas gets the bytes, in the stream of the byte guard
(`io.csv_bytes`), and pandas is told never to make an index (`index_col=False`).

A read of the first rows only is checked for those rows: a sample is not refused for a later record.

Rule: a value stands under the name at its position. Extra fields at the end of a record that are
all empty (nothing between the delimiters, or `""`) are cut out of the stream, as a spreadsheet or an
export with a delimiter at the end writes them, so pandas sees the header's width. A record with an
extra field that holds anything, a blank included, is refused. So is a record with fewer fields than
the header: pandas would leave its last columns empty, but a cell missing in the middle looks the
same and moves every later value under the name before it. A blank record is no record.

The records are those of pandas and of the stdlib `csv` parser: a quote opens a field only at its
start, and a quoted field can hold delimiters and line ends. Vector parsers (simdcsv, DuckDB) look
at the structural bytes only, and so does the quick way here: a block of lines is cut down to its
delimiters, quotes and line ends. When each stretch between two of the other marks holds an even
number of quotes, no quoted field holds a delimiter or a line end, and the delimiters left in a line
are its fields less one. `csv` counts any other block. A quoted field that is open at the end of a
block is not read again: only its closing quote is looked for.

pandas has two parsers and they skip different records as blank. `_is_blank` is the one rule here,
for the header and for the count, and it follows the parser pandas takes for the delimiter. The
Python parser counts a blank record as one of the rows a read asks for and drops it afterwards, so
blank records are cut out of its stream: a short read is then the end of the file, as with the other.
"""

from __future__ import annotations

import csv
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Protocol

# The stdlib csv parser caps a field at 131072 characters; pandas has no such cap. Raise it to the
# platform maximum so a large text or JSON field is not falsely refused, narrowing on platforms where
# sys.maxsize overflows the C long. It holds for every csv read of the process, the headerless scan
# of `profile/_csv_reader.py` included.
_limit = sys.maxsize
while True:
    try:
        csv.field_size_limit(_limit)
        break
    except OverflowError:
        _limit //= 2

# The refusal for a detail text: positions and counts, never a cell.
WidthRefusal = Callable[[str], Exception]


class Records(Protocol):
    """What `csv.reader` returns: the records, and how many lines it has read."""

    line_num: int

    def __iter__(self) -> Iterator[list[str]]: ...


# (lines, delimiter) -> the records. The CSV reader module owns the engine's one `csv.reader` call.
ReadRecords = Callable[[Iterable[str], str], Records]


def takes_c_parser(delimiter: str) -> bool:
    """Whether pandas reads with its C parser: its own test, one byte in the file system's encoding."""
    return len(delimiter.encode(sys.getfilesystemencoding() or "utf-8", "surrogateescape")) == 1


def is_blank_record(record: Sequence[str]) -> bool:
    """A record of no field, or of one with only white space, in quotes or not: what the headerless
    scan and the Python parser of pandas skip."""
    return len(record) <= 1 and (not record or not record[0].strip())


_BOM = b"\xef\xbb\xbf"
TWO_MARKS = "starts with two byte order marks; save it again as UTF-8"


def two_marks(head: bytes) -> bool:
    """Whether a file whose first bytes are `head` starts with two byte order marks. Every CSV
    reader asks this of the raw bytes and refuses: a parser takes off one mark and another part of
    the read can take off the second."""
    return head.startswith(_BOM * 2)


class RawStart:
    """The check of the first bytes alone, for a guarded read that counts no fields."""

    def __init__(self, refuse: Callable[[str], Exception]) -> None:
        self._refuse = refuse
        self._head: bytes | None = b""  # None once the start has passed

    def feed(self, piece: bytes) -> bytes:
        if self._head is None:
            return piece
        self._head += piece
        return self.end() if len(self._head) >= 2 * len(_BOM) else b""

    def end(self) -> bytes:
        head, self._head = self._head or b"", None
        if two_marks(head):
            raise self._refuse(TWO_MARKS)
        return head


_BLANKS = " \t"


class RecordWidths:
    """Counts the fields of each record of a CSV with a header, piece by piece, or of the first
    `rows` records for a read that returns no more.

    `feed` takes the next piece of the file and `end` closes it; both return the bytes for the parser.
    They raise the caller's refusal at the first record with an extra field that holds something,
    before the parser gets its line."""

    def __init__(
        self,
        delimiter: str,
        refuse: WidthRefusal,
        read: ReadRecords,
        rows: int | None = None,
    ) -> None:
        self._rows = rows
        self._done = False
        self._delimiter = delimiter
        self._mark = delimiter.encode()
        self._c_parser = takes_c_parser(delimiter)
        self._drop: bytes | None = None  # every byte but the marks, for the quick way
        if self._c_parser and len(self._mark) == 1 and self._mark != b'"':
            self._drop = bytes(set(range(256)) - {*b'"\n', *self._mark})
        self._refuse = refuse
        self._read = read
        self._blanks = _BLANKS.replace(delimiter, "") + "\r"
        self._expected: int | None = None  # the header's width, once it is read
        self._end_note = ""
        self._started = False
        self._ending = False  # the file is at its end
        self._tail: list[bytes] = []  # the pieces of a line without its end yet
        self._open = 0  # the fields so far of a record that ends inside a quoted field
        self._open_line = 0  # the line where that record starts
        # The Python parser: whole lines of a record that is still open wait in `_tail`, because the
        # record can be blank. They are read again when there is twice as much, so the work stays linear.
        self._wait = 0
        self._records = 0  # complete records after the header
        self._lines = 0  # lines before the current block

    def feed(self, piece: bytes) -> bytes:
        """The next piece, checked: the whole lines there are so far."""
        if self._done:
            piece, self._tail = b"".join([*self._tail, piece]), []
            return piece
        cut = piece.rfind(b"\n") + 1
        if not cut:
            self._tail.append(piece)
            return b""
        if self._wait > sum(map(len, self._tail)) + len(piece):
            self._tail.append(piece)
            return b""
        self._tail.append(piece[:cut])
        block, self._tail = b"".join(self._tail), [piece[cut:]]
        return self._block(block)

    @property
    def open_at_end(self) -> bool:
        """Whether the file ended inside a quoted field (not known for a read of the first rows
        that had all of them before that field)."""
        return self._ending and self._open > 0

    def end(self) -> bytes:
        """What is left at the end of the file: a last line without a line end."""
        self._ending = True
        block, self._tail = b"".join(self._tail), []
        if self._done or not block:
            return block
        added = b"" if block.endswith(b"\n") else b"\n"
        return self._block(block + added).removesuffix(added)

    def _block(self, block: bytes) -> bytes:
        """Count the records of whole lines and drop their empty extra fields."""
        if not self._started:
            self._started = True
            if two_marks(block):
                raise self._refuse(TWO_MARKS)
            if block.startswith(_BOM):
                # Neither parser gets the mark: the Python one takes a quote after it as text.
                return self._block(block[len(_BOM) :])
        before, head = 0, b""  # fields of the open record in earlier blocks; bytes to pass on as is
        if self._open:
            after = _closing_quote(block)
            if after < 0:
                self._lines += block.count(b"\n")
                return block
            self._lines += block.count(b"\n", 0, after)
            # The rest of that field is unquoted text: a letter keeps a quote after it literal.
            letter = b"y" if self._mark == b"x" else b"x"
            head, block = block[:after], letter + block[after:]
            before, self._open = self._open - 1, 0
        ends = None if self._expected is None else self._line_ends(block)
        if ends is None:
            block = self._count_parsed(block, before)
        else:
            block = self._count_lines(block, ends, before)
        # A quoted field that is open, or a line in waiting that has a quote, is still followed, so
        # the read knows whether the file closed it.
        enough = self._rows is not None and self._records >= self._rows
        self._done = self._done or (
            enough and not (self._open or self._wait or any(b'"' in p for p in self._tail))
        )
        return head + block[1:] if head else block

    def _is_blank(self, line: str, record: list[str]) -> bool:
        """Whether pandas skips a record: `line` is its first line, `record` its fields.

        The C parser skips a line of only spaces and tabs that are no delimiter."""
        return not line.strip(self._blanks) if self._c_parser else is_blank_record(record)

    def _line_ends(self, block: bytes) -> list[int] | None:
        """The delimiters of each line, or None when a quoted field may hold a mark."""
        if self._drop is None:
            return None
        marks = block.translate(None, self._drop)
        if b'"' in marks:
            marks = marks.replace(b'""', b"")
            if b'"' in marks:
                return None
        return list(map(len, marks.split(b"\n")))[:-1]

    def _count_lines(self, block: bytes, ends: list[int], before: int) -> bytes:
        """Count when each line is one record. `ends` is one less than the fields of each."""
        ends[0] += before
        limit = self._expected or 0
        least = limit - 1
        if max(ends) >= limit or min(ends) < least:
            lines = block.split(b"\n")
            for at, count in enumerate(ends):
                if count == least:
                    continue
                if count < least:
                    if count or not self._is_blank(lines[at].decode("latin-1"), []):
                        record = self._records + self._filled(block, ends[: at + 1])
                        self._stop(record, at, count + 1)
                        break
                    continue
                kept = self._without_empty(lines[at], count + 1 - limit)
                if kept is None:
                    record = self._records + self._filled(block, ends[: at + 1])
                    self._stop(record, at, count + 1)
                    break
                lines[at] = kept
            filled, block = self._filled(block, ends), b"\n".join(lines)
        else:
            filled = self._filled(block, ends)
        self._records += filled
        self._lines += len(ends)
        self._open_line = 0
        return block

    def _without_empty(self, line: bytes, extra: int) -> bytes | None:
        """`line` without its last `extra` fields, or None when one of them holds something."""
        if self._mark == b'"':
            return None
        text = line.removesuffix(b"\r")
        rest, end = text, line[len(text) :]
        if text.endswith(self._mark * extra):
            rest = text[: -extra * len(self._mark)]
        else:
            for _ in range(extra):
                rest = rest.removesuffix(b'""')
                if not rest.endswith(self._mark):
                    return None
                rest = rest[: -len(self._mark)]
        if self._expected == 1 and not rest.strip():
            # One blank field alone would be a blank line, and pandas drops the record: keep it in quotes.
            return b'"' + rest + b'"' + end
        return rest + end

    def _filled(self, block: bytes, ends: list[int]) -> int:
        """How many of the first lines of `block` pandas does not skip as blank."""
        if 0 not in ends:
            return len(ends)
        lines = block.split(b"\n")
        return sum(
            1
            for line, count in zip(lines, ends, strict=False)
            if count or not self._is_blank(line.decode("latin-1"), [])
        )

    def _count_parsed(self, block: bytes, before: int) -> bytes:
        # The last item of the split is the empty text after the last line end. `csv` gives it as
        # an empty record, or takes it into the record whose quoted field is still open.
        lines = block.decode("utf-8", "surrogateescape").split("\n")
        if self._expected is not None and not self._open_line:
            widths = list(map(len, self._read(lines, self._delimiter)))
            empty = widths.count(0)
            quick = widths[-1] == 0 and 1 not in widths and (self._c_parser or empty == 1)
            if quick and set(widths) <= {0, self._expected}:
                self._records += len(widths) - empty
                self._lines += len(lines) - 1
                return block
        cuts, read = self._walk(lines, before)
        if not cuts and read == len(lines) - 1:
            return block
        raw = block.split(b"\n")
        if read < len(lines) - 1:
            held = b"\n".join(raw[read:])
            self._tail, self._wait = [held, *self._tail], 2 * len(held)
        kept = (cuts.get(at, line) for at, line in enumerate(raw[:read]))
        return b"".join(line + b"\n" for line in kept if line is not None)

    def _walk(self, lines: list[str], before: int) -> tuple[dict[int, bytes | None], int]:
        """`_count_parsed` record by record: the header, an open field, a blank, short or wide record.
        Returns the lines that change (None: the line goes), and how many lines are done with."""
        self._wait = 0
        cuts: dict[int, bytes | None] = {}
        reader = self._read(lines, self._delimiter)
        start = 0
        for record in reader:
            width = len(record) + before
            is_open = reader.line_num == len(lines) and bool(record)
            if width > (self._expected or width):
                extra = width - (self._expected or width)
                last, kept = reader.line_num - 1, None
                # The Python parser has no form for a record of one blank field, so it is refused.
                lost = width - extra == 1 and not self._c_parser and not record[0].strip()
                if not is_open and not lost and not any(record[-extra:]):
                    # Empty fields hold no line end, so all of them are on the record's last line.
                    line = lines[last].encode("utf-8", "surrogateescape")
                    kept = self._without_empty(line, extra)
                if kept is None:
                    self._stop(self._records + 1, start, width, complete=not is_open)
                    if not is_open:
                        break  # past the rows that are asked for
                else:
                    cuts[last] = kept
            if is_open and not self._c_parser and not self._ending:
                self._lines += start
                return cuts, start
            if is_open:
                self._open_line = self._open_line or self._lines + start + 1
                self._open = width
                break
            # A record that began in an earlier block has a quote, so the C parser keeps it.
            blank = not self._open_line and self._is_blank(lines[start], record)
            if not blank and self._expected is not None and width < self._expected:
                self._stop(self._records + 1, start, width)
                break  # past the rows that are asked for
            if blank and not self._c_parser:
                for at in range(start, reader.line_num):
                    cuts[at] = None
            if self._expected is None:
                self._expected = None if blank else width
                self._end_note = "" if blank or record[-1] else ". The header's last name is empty"
            elif not blank:
                self._records += 1
            before, start, self._open_line = 0, reader.line_num, 0
        self._lines += len(lines) - 1
        return cuts, len(lines) - 1

    def _stop(self, record: int, line: int, found: int, *, complete: bool = True) -> None:
        if self._rows is not None and record > self._rows:
            self._done = True  # every later record is past the rows too
            return
        at = (self._open_line if line == 0 else 0) or self._lines + line + 1
        # Records count from 1 after the header, as rows do.
        # An open quoted field ends in a later piece, and more fields can follow it.
        count = found if complete else f"at least {found}"
        fields = "field" if count == 1 else "fields"
        if found < (self._expected or 0):
            repair = (
                "; a cell may be missing in the middle of the row. A row that leaves out empty "
                f"cells at its end needs its delimiters{self._end_note}"
            )
        else:
            repair = (
                ", and the extra fields are not all empty; put quotes around a value that holds "
                "the delimiter, remove the extra fields, or name every field in the header"
            )
        raise self._refuse(
            f"record {record} (line {at}) has {count} {fields} but the header has "
            f"{self._expected}{repair}"
        )


def closed_records(
    lines: Iterable[str], delimiter: str, read: ReadRecords, unclosed: Callable[[], Exception]
) -> Iterator[tuple[int, list[str]]]:
    """Each record with the line it ends on, refusing a file that ends inside a quoted field. `csv`
    says nothing of that, so it is handed one more line, which an open field takes in."""
    ended = False

    def one_more() -> Iterator[str]:
        nonlocal ended
        yield from lines
        ended = True
        yield "end\n"

    reader = read(one_more(), delimiter)
    done = 0  # the lines of the records before this one
    for record in reader:
        if ended:
            if reader.line_num - done > 1:
                raise unclosed()
            return
        done = reader.line_num
        yield done, record


def _closing_quote(block: bytes) -> int:
    """The place after the quote that closes the field `block` starts in, or -1. `block` ends with
    a line end, so a quote always has a byte after it."""
    at = block.find(b'"')
    while at >= 0:
        if block[at + 1 : at + 2] != b'"':
            return at + 1
        at = block.find(b'"', at + 2)
    return -1


__all__ = [
    "ReadRecords",
    "RecordWidths",
    "Records",
    "WidthRefusal",
    "closed_records",
    "is_blank_record",
    "takes_c_parser",
]
