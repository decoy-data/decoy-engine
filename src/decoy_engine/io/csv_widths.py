"""The width check of every pandas CSV read: no record has more fields than the header.

pandas gives such a file no error to rely on. When the first record is wider than the header it
takes the first fields as row labels, so every value stands under the wrong name. It does not look
at the width of the first record of a block of rows, nor of any record when only some columns are
read. So this check counts the fields before pandas gets the bytes, in the stream of the byte guard
(`io.csv_bytes`), and pandas is told never to make an index (`index_col=False`).

A read of the first rows only is checked for those rows: a sample is not refused for a later record.

Rule: a value stands under the name at its position. Extra fields at the end of a record that are
all empty (nothing between the delimiters, or `""`) are cut out of the stream, as a spreadsheet or an
export with a delimiter at the end writes them, so pandas sees the header's width. A record with an
extra field that holds anything, a blank included, is refused. A shorter record passes: pandas leaves
its last columns empty and moves no value.

The records are those of pandas and of the stdlib `csv` parser: a quote opens a field only at its
start, and a quoted field can hold delimiters and line ends. Vector parsers (simdcsv, DuckDB) look
at the structural bytes only, and so does the quick way here: a block of lines is cut down to its
delimiters, quotes and line ends. When each stretch between two of the other marks holds an even
number of quotes, no quoted field holds a delimiter or a line end, and the delimiters left in a line
are its fields less one. `csv` counts any other block. A quoted field that is open at the end of a
block is not read again: only its closing quote is looked for.

pandas has two parsers and they skip different records as blank. `_is_blank` is the one rule here,
for the header and for the count, and it follows the parser pandas takes for the delimiter.
"""

from __future__ import annotations

import csv
import sys
from collections.abc import Callable, Iterable, Iterator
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


def _takes_c_parser(delimiter: str) -> bool:
    """Whether pandas reads with its C parser: its own test, one byte in the file system's encoding."""
    return len(delimiter.encode(sys.getfilesystemencoding() or "utf-8", "surrogateescape")) == 1


_BOM = b"\xef\xbb\xbf"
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
        self._c_parser = _takes_c_parser(delimiter)
        self._drop: bytes | None = None  # every byte but the marks, for the quick way
        if self._c_parser and len(self._mark) == 1 and self._mark != b'"':
            self._drop = bytes(set(range(256)) - {*b'"\n', *self._mark})
        self._refuse = refuse
        self._read = read
        self._blanks = _BLANKS.replace(delimiter, "") + "\r"
        self._expected: int | None = None  # the header's width, once it is read
        self._started = False
        self._tail: list[bytes] = []  # the pieces of a line without its end yet
        self._open = 0  # the fields so far of a record that ends inside a quoted field
        self._open_line = 0  # the line where that record starts
        self._open_text = ""  # that field so far, as far as `_is_blank` asks: white space or not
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
        self._tail.append(piece[:cut])
        block, self._tail = b"".join(self._tail), [piece[cut:]]
        return self._block(block)

    def end(self) -> bytes:
        """What is left at the end of the file: a last line without a line end."""
        block, self._tail = b"".join(self._tail), []
        if block and not self._done:
            return self._block(block + b"\n")[:-1]
        return block

    def _block(self, block: bytes) -> bytes:
        """Count the records of whole lines and drop their empty extra fields."""
        if not self._started:
            self._started = True
            if self._c_parser and block.startswith(_BOM):
                # The Python parser splits the fields with the mark in the text.
                return _BOM + self._block(block[len(_BOM) :])
        before, head = 0, b""  # fields of the open record in earlier blocks; bytes to pass on as is
        if self._open:
            after = _closing_quote(block)
            inside = block if after < 0 else block[: after - 1]
            self._open_text += inside.decode("utf-8", "surrogateescape").strip()[:1]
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
        self._done = self._done or (self._rows is not None and self._records >= self._rows)
        return head + block[1:] if head else block

    def _is_blank(self, line: str, record: list[str]) -> bool:
        """Whether pandas skips a record: `line` is its first line, `record` its fields.

        The C parser skips a line of only spaces and tabs that are no delimiter. The Python parser
        skips a record of one field with only white space, in quotes or not."""
        if self._c_parser:
            return not line.strip(self._blanks)
        return not record or (len(record) == 1 and not record[0].strip())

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
        if max(ends) >= limit:
            lines = block.split(b"\n")
            for at, count in enumerate(ends):
                if count < limit:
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
            if widths[-1] == 0 and 1 not in widths and max(widths) <= self._expected:
                self._records += len(widths) - widths.count(0)
                self._lines += len(lines) - 1
                return block
        cuts = self._walk(lines, before)
        if not cuts:
            return block
        raw = block.split(b"\n")
        for at, kept in cuts.items():
            raw[at] = kept
        return b"\n".join(raw)

    def _walk(self, lines: list[str], before: int) -> dict[int, bytes]:
        """`_count_parsed` record by record: the header, an open field, a blank or a wide record.
        Returns the lines that lose empty extra fields."""
        cuts: dict[int, bytes] = {}
        reader = self._read(lines, self._delimiter)
        start = 0
        for record in reader:
            width = len(record) + before
            is_open = reader.line_num == len(lines) and bool(record)
            if width > (self._expected or width):
                extra = width - (self._expected or width)
                last, kept = reader.line_num - 1, None
                first = self._open_text + record[0][1:] if self._open_line else record[0]
                # The Python parser has no form for a record of one blank field, so it is refused.
                lost = width - extra == 1 and not self._c_parser and not first.strip()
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
            if is_open:
                if not self._open_line:
                    self._open_line = self._lines + start + 1
                    self._open_text = ""
                self._open = width
                self._open_text += record[-1].strip()[:1]
                break
            if self._open_line:
                # It began in an earlier block, with a quote: only the Python parser can skip it.
                text = self._open_text + record[0][1:]
                blank = not self._c_parser and width == 1 and not text.strip()
            else:
                blank = self._is_blank(lines[start], record)
            if self._expected is None:
                self._expected = None if blank else width
            elif not blank:
                self._records += 1
            before, start, self._open_line = 0, reader.line_num, 0
        self._lines += len(lines) - 1
        return cuts

    def _stop(self, record: int, line: int, found: int, *, complete: bool = True) -> None:
        if self._rows is not None and record > self._rows:
            self._done = True  # every later record is past the rows too
            return
        at = (self._open_line if line == 0 else 0) or self._lines + line + 1
        # Records count from 1 after the header, as rows do.
        # An open quoted field ends in a later piece, and more fields can follow it.
        count = found if complete else f"at least {found}"
        raise self._refuse(
            f"record {record} (line {at}) has {count} fields but the header has {self._expected}, "
            "and the extra fields are not all empty; put quotes around a value that holds the "
            "delimiter, remove the extra fields, or name every field in the header"
        )


def _closing_quote(block: bytes) -> int:
    """The place after the quote that closes the field `block` starts in, or -1. `block` ends with
    a line end, so a quote always has a byte after it."""
    at = block.find(b'"')
    while at >= 0:
        if block[at + 1 : at + 2] != b'"':
            return at + 1
        at = block.find(b'"', at + 2)
    return -1


__all__ = ["ReadRecords", "RecordWidths", "Records", "WidthRefusal"]
