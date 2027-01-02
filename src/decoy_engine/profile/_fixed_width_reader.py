"""Fixed-width file reader: turns a newline-delimited fixed-width file
into a pandas DataFrame per a `FixedWidthLayout` column-spec (S4,
engine-finish-open-ended program).

Record model (frozen by `FixedWidthLayout`, see `config._fixed_width`):
each line in the file is one record. Every column is sliced from that
line by its `[start, start + width)` half-open character range (0-based
`start`), the declared pad character is stripped from the side implied
by `align`, and the stripped string is cast to the column's declared
type.

Deliberately hand-rolled rather than `pandas.read_fwf`: pandas' fixed-
width reader assumes whitespace-only field padding and does its own
implicit dtype/NaN inference, neither of which honors an arbitrary
`pad` character or this module's fail-closed cast contract (no silent
coercion to NaN/default on a bad value). Direct `(start, width)`
slicing is the plain, established convention for fixed-width records
(the same one `pandas.read_fwf`'s `colspecs` uses internally) with full
control over padding and casting.

Outside the columns: unless `exact_record_width` is false, every character in a gap or after the
last column must be a space (refused otherwise), and unless it is set, lines of another length
than the first are counted for one run warning (`profile._types.note_spread`). `true` adds the exact
length.

Fail-closed, no silent truncation or coercion: a line shorter than the
layout's required width raises before any column is sliced from it; a
value that fails its declared type-cast raises naming the column, never
substituting a default. Neither error embeds the offending cell value,
and neither chains it in via `__cause__` or `__context__` (see
`errors.FixedWidthParseError` and `_cast_value` below) -- source files
may carry PII, and a chained cause OR context leaks through
tracebacks/`logging.exception`/`exc_info=True` even when the message
itself is clean. Bad data never raises inside the code that holds it:
`_cast_value` and `iter_fixed_width_records` return a failure message (position,
column name, value length, caster type name) instead of raising, and
`read_fixed_width` raises only after they have returned, from a frame
that holds no line, value or record. This covers errors about the data;
a failure that is not (a disk error mid-read, running out of memory) may
surface from a frame holding records, as in any data-processing code --
see docs/security/error-reporting-and-data-exposure.md. An exception raised while another is
being handled gets it attached as `__context__` even with `from None`,
which is why no raise happens inside an `except` block here.

Zero-padded numerics: an `int`/`float` column whose pad character
strips the value down to `""` is retried against the RAW (unstripped)
slice before erroring, so a genuine zero-padded numeric (pad="0",
align="right", raw "0000") parses to `0` rather than failing. An
honestly-blank numeric field (raw is pure whitespace/pad with no
digits, e.g. "   ") still fails the cast and raises -- whitespace is
never silently coerced to a default.
"""

from __future__ import annotations

import errno
import os
import stat
from collections.abc import Generator, Iterator
from dataclasses import dataclass
from typing import Any, BinaryIO, NoReturn, cast

import pandas as pd
import pyarrow as pa
from pydantic import ValidationError as PydanticValidationError

from decoy_engine import fileaccess
from decoy_engine._execution_error import name_repr, name_text
from decoy_engine.config._fixed_width import FixedWidthColumn, FixedWidthLayout
from decoy_engine.errors import (
    ConfigError,
    FixedWidthBytePositionsError,
    FixedWidthOutsideColumnsError,
    FixedWidthParseError,
    FixedWidthRecordOverlongError,
)
from decoy_engine.fileaccess import FileAccess, FileHandle, FileRequest, FileRole
from decoy_engine.profile._types import LineSpread, note_spread

_CASTERS: dict[str, type] = {
    "str": str,
    "int": int,
    "float": float,
}

# The Arrow type of each layout type. Every reader of a layout takes its schema from here, so a
# lazy read and a resident read of the same file give the same types, with or without records.
LAYOUT_ARROW_TYPES: dict[str, pa.DataType] = {
    "str": pa.string(),
    "int": pa.int64(),
    "float": pa.float64(),
}


def layout_arrow_schema(spec: FixedWidthLayout) -> pa.Schema:
    """The Arrow schema a layout declares, in layout order."""
    return pa.schema([(c.name, LAYOUT_ARROW_TYPES[c.type]) for c in spec.columns])


def _empty_frame(spec: FixedWidthLayout) -> pd.DataFrame:
    """The zero-record frame, typed by the layout.

    With no value to infer from, an object column converts to Arrow `null` in
    `pa.Table.from_pandas`, and an `int` field would lose its type too. Here a text field is
    a pandas `string` column and a number field is `int64` or `float64`, so the converted
    table has `layout_arrow_schema(spec)`.
    """
    text = pd.StringDtype("python")
    return (
        layout_arrow_schema(spec)
        .empty_table()
        .to_pandas(types_mapper=lambda t: text if t == pa.string() else None)
    )


def _strip_pad(raw: str, column: FixedWidthColumn) -> str:
    """Strip `column.pad` from the side implied by `column.align`."""
    if column.align == "left":
        return raw.rstrip(column.pad)
    return raw.lstrip(column.pad)


def _cast_value(
    stripped: str, raw: str, column: FixedWidthColumn, *, path: str, line_no: int
) -> tuple[Any, str | None]:
    """Return `(value, None)`, or `(None, message)` when the cast fails.

    Never raises: the caller raises from a frame that holds no file data (see
    `read_fixed_width`), and the message carries only position, column name
    and value length, never the value.
    """
    caster = _CASTERS[column.type]
    candidate = stripped
    if stripped == "" and column.type in ("int", "float"):
        # A legitimate zero-padded numeric (e.g. pad="0", align="right",
        # raw "0000") strips down to "" -- `_strip_pad` can't tell "all
        # digits happen to equal the pad character" apart from "there is
        # no value here". Retry the cast on the RAW (unstripped) slice:
        # `int("0000") == 0` succeeds for genuine zero-padded data, while
        # an honestly-blank numeric field (raw is pure pad/whitespace,
        # e.g. "   ") still fails `int("   ")`/`float("   ")` -- whitespace
        # is never silently coerced to 0.
        candidate = raw
    try:
        return caster(candidate), None
    except (ValueError, TypeError) as exc:
        # The caught exception's text embeds the raw value, so only its type
        # name is disclosed.
        return None, (
            f"{_render_path(path)}: line {line_no}: column {name_repr(column.name)} "
            f"(value length {len(candidate)}) cannot cast to type {column.type!r} "
            f"(caster raised {type(exc).__name__}). "
            "Fix the value in the file or the column type in the layout."
        )


def _render_path(path: str) -> str:
    """`path` with control and unpaired-surrogate characters escaped, so an
    error message stays one line and always encodes as UTF-8."""
    return "".join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in path)


def _resolve_layout(layout: FixedWidthLayout | dict[str, Any], *, path: str) -> FixedWidthLayout:
    """Return `layout` as a `FixedWidthLayout`, validating a dict.

    A dict is schema-shape detail (field names, declared widths/types),
    not file content, but there is no reason to chain the pydantic error
    in either: only the error count is kept, and the wrapper is raised
    after the `except` block has exited (see the module docstring).
    """
    if isinstance(layout, FixedWidthLayout):
        return layout
    error_count = 0
    try:
        return FixedWidthLayout.model_validate(layout)
    except PydanticValidationError as exc:
        error_count = exc.error_count()
    raise ConfigError(
        f"{_render_path(path)}: fixed_width layout failed schema validation "
        f"({error_count} error(s)); see FixedWidthLayout for the expected shape."
    )


def declared_layout_schema(layout: Any) -> pa.Schema | None:
    """`layout_arrow_schema` of a config's layout, or None when it is no valid layout."""
    try:
        return layout_arrow_schema(_resolve_layout(layout, path="layout"))
    except ConfigError:
        return None


@fileaccess.entry_point
def read_fixed_width(
    path: str | os.PathLike[str],
    layout: FixedWidthLayout | dict[str, Any],
    *,
    max_records: int | None = None,
    file_access: FileAccess | None = None,
    role: FileRole = FileRole.SOURCE,
    field_key: str = "source.path",
) -> pd.DataFrame:
    """Parse a fixed-width file at `path` into a DataFrame per `layout`.

    Args:
        path: filesystem path (`str` or `os.PathLike[str]`) to the
            newline-delimited fixed-width file. Records end at `\n`; a
            `\r\n` ends a record too, and any other `\r` is a character of the line.
        layout: a `FixedWidthLayout` instance, or the equivalent plain
            dict a validated `PipelineConfig` carries at `FileSource.layout`
            (e.g. `PipelineConfig.model_validate(...).model_dump()`'s
            output for that field). A dict is re-validated through
            `FixedWidthLayout.model_validate`, so a caller handing in a
            malformed dict fails loud here too, as a `ConfigError`,
            rather than propagating a raw pydantic `ValidationError` or a
            `KeyError`/`AttributeError`.
        max_records: SC7a bounded-read cap. `None` (default) reads every
            record. Otherwise must be a non-negative `int`: the file is
            read only up to and including the line that produces the
            `max_records`-th record: lines are read in binary one at a
            time, so no bytes past that line are decoded or examined
            (buffered I/O may still fetch them from disk) -- a bounded
            profiling sample never reads one line past what it needed,
            let alone the whole file. `0` reads zero lines. A skipped
            blank line does not count against the cap.

    Returns:
        One row per non-blank line (or `max_records` of them, if capped),
        one column per `layout.columns` entry (in layout order), each
        cast to its declared type. A wholly blank line (zero characters
        once the newline is stripped) is skipped -- it carries no data to
        lose, matching the blank-line convention of `pandas.read_csv`.
        With no record, each column is still typed by the layout (a text
        field is a pandas `string` column), so `pa.Table.from_pandas`
        gives `layout_arrow_schema(layout)`, the schema of a lazy read.

    Raises:
        TypeError: `max_records` is not an `int` (a `bool` counts as not
            an `int` here, since `True`/`False` as a record count is
            almost certainly a caller mistake, not an intentional 0/1), or
            `path` is not a `str` or does not resolve to one via
            `os.fspath` (e.g. a `bytes` path).
        ValueError: `max_records` is negative, or `path` contains a NUL
            character.
        ConfigError: `layout` is a dict that fails `FixedWidthLayout`'s
            schema validation.
        FixedWidthParseError: a non-blank line is shorter than the
            layout's required width (`FixedWidthLayout.record_width`), holds a
            character that is not a space outside the declared columns
            (`FixedWidthOutsideColumnsError`, unless `exact_record_width` is
            false), a
            sliced value fails its column's declared cast, or a line's
            bytes are not valid UTF-8 (reported with that line's number).
        OSError: `path` does not exist or cannot be opened (e.g. the
            built-in `FileNotFoundError`, `PermissionError`, `IsADirectoryError`),
            or the read fails part-way. Passed through unwrapped. An open
            failure happens before any content is read; a mid-read failure is
            outside the data-error guarantee and its traceback frames may hold
            records already parsed (see
            docs/security/error-reporting-and-data-exposure.md).
        FileAccessDenied: the installed policy refused `path` for `role`
            (`file_access`, `role` and `field_key` name who asks and for what).
    """
    if isinstance(max_records, bool) or not isinstance(max_records, (int, type(None))):
        raise TypeError(f"max_records must be an int or None, got {type(max_records).__name__}")
    if max_records is not None and max_records < 0:
        raise ValueError(f"max_records must be >= 0, got {max_records}")

    path = os.fspath(path)
    if not isinstance(path, str):
        raise TypeError(f"path must be a str or os.PathLike[str], got {type(path).__name__}")
    if "\x00" in path:
        raise ValueError("path must not contain a NUL character")
    handle = fileaccess.current().open_read(FileRequest(role, "read", path, field_key))
    try:
        return read_fixed_width_handle(handle, layout, max_records=max_records)
    finally:
        handle.close()


@dataclass(frozen=True)
class RecordFailure:
    """The first bad line of a fixed-width read: a value-free message and position, never data."""

    message: str
    line: int | None = None
    column: str | None = None
    expected_length: int | None = None
    found_length: int | None = None
    kind: type[FixedWidthParseError] = FixedWidthParseError


def _decode_line(raw_bytes: bytes) -> str | None:
    """The line without its terminator, or None when it is not UTF-8.

    Exactly one terminator is removed: `\r\n`, or `\n`. Any other carriage return stays in the
    line as a character, so `A\r\r\n` is `A\r` (text outside the columns) and a last line that
    ends in a lone `\r` with no `\n` keeps it.

    Its own frame, so the `UnicodeDecodeError` (which holds the raw bytes) is
    gone before the generator yields a failure.
    """
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return None
    for end in ("\r\n", "\n"):
        if text.endswith(end):
            return text[: -len(end)]
    return text


def _byte_hint(line: str, required_width: int) -> str:
    """Names byte positions as the likely cause of a short line whose length in bytes would fit.

    Computed from the line already read, so it costs no second pass."""
    if line.isascii() or len(line.encode("utf-8")) < required_width:
        return ""
    return (
        " The line is long enough in bytes: the file may have been written by byte positions, "
        "and layout positions count characters."
    )


def _frame_failure(
    line: str, spec: FixedWidthLayout, rendered: str, line_no: int
) -> RecordFailure | None:
    """The failure for a line that is too long or too short for the layout, else None."""
    required_width = spec.record_width
    if spec.exact_record_width and len(line) > required_width:
        kind: type[FixedWidthParseError] = FixedWidthRecordOverlongError
        message = (
            f"{rendered}: line {line_no}: record is {len(line)} chars, "
            f"longer than the layout's exact {required_width} chars (framing error). "
            "Fix the line or the layout."
        )
    elif len(line) < required_width:
        kind = FixedWidthParseError
        message = (
            f"{rendered}: line {line_no}: record is {len(line)} chars, "
            f"shorter than the layout's required {required_width} chars (row-width mismatch). "
            "Fix the line, or the column start and width values of the layout."
            + _byte_hint(line, required_width)
        )
    else:
        return None
    return RecordFailure(
        message, line=line_no, expected_length=required_width, found_length=len(line), kind=kind
    )


def _outside_ranges(spec: FixedWidthLayout) -> list[tuple[int, int | None]]:
    """The character ranges no column reads: each gap between two columns, then everything after
    the last column (`None` end)."""
    ranges: list[tuple[int, int | None]] = []
    end = spec.columns[0].start
    if end:
        ranges.append((0, end))
    for column in spec.columns:
        if column.start > end:
            ranges.append((end, column.start))
        end = column.start + column.width
    ranges.append((end, None))
    return ranges


def _outside_failure(
    line: str, ranges: list[tuple[int, int | None]], rendered: str, line_no: int
) -> RecordFailure | None:
    """The failure for the first character outside the declared columns that is not a space.

    The message holds the line and the 0-based position, never the character."""
    for start, end in ranges:
        part = line[start:end]
        if not part.strip(" "):
            continue
        position = start + len(part) - len(part.lstrip(" "))
        message = (
            f"{rendered}: line {line_no}: a character outside the declared columns (position "
            f"{position}) is not a space. A value may have shifted out of its column. Fix the "
            "line or the layout, declare the field as a column, or set exact_record_width to "
            "false."
        )
        return RecordFailure(message, line=line_no, kind=FixedWidthOutsideColumnsError)
    return None


class _Lengths:
    """Counts the lines whose length in characters differs from the first line's, and whether
    every line has one length in bytes. A few integers of state."""

    def __init__(self) -> None:
        self._first: int | None = None
        self._first_bytes = 0
        self._same_bytes = True
        self._rows = 0
        self._first_line = 0

    def see(self, line: str, line_no: int) -> None:
        length = len(line)
        size = length if line.isascii() else len(line.encode("utf-8"))
        if self._first is None:
            self._first, self._first_bytes = length, size
            return
        self._same_bytes = self._same_bytes and size == self._first_bytes
        if length != self._first:
            self._rows += 1
            self._first_line = self._first_line or line_no

    def spread(self) -> LineSpread | None:
        return LineSpread(self._rows, self._first_line) if self._rows else None

    def byte_positions(self, rendered: str) -> RecordFailure | None:
        """The failure for a file whose lines agree in bytes and differ in characters: written by
        byte positions. A single line, or ASCII text (bytes are characters), never gets here."""
        if not (self._rows and self._same_bytes):
            return None
        message = (
            f"{rendered}: every line has the same length in bytes but the lines differ in "
            f"characters (the first is line {self._first_line}), so the file looks written by byte "
            "positions. Layout positions count characters. Save the file with positions in "
            "characters, or in a one-byte encoding converted to UTF-8 by position, or set "
            "exact_record_width to false."
        )
        return RecordFailure(message, line=self._first_line, kind=FixedWidthBytePositionsError)


def _parse_line(
    line: str, spec: FixedWidthLayout, path: str, line_no: int
) -> tuple[dict[str, Any] | None, RecordFailure | None]:
    """Slice and cast one framed line: `(row, None)` or `(None, failure)`.

    The column locals live here, not in the generator, so none outlives a
    failure yield.
    """
    row: dict[str, Any] = {}
    for column in spec.columns:
        raw_value = line[column.start : column.start + column.width]
        stripped = _strip_pad(raw_value, column)
        value, cast_failure = _cast_value(stripped, raw_value, column, path=path, line_no=line_no)
        if cast_failure is not None:
            return None, RecordFailure(cast_failure, line=line_no, column=name_text(column.name))
        row[column.name] = value
    return row, None


def iter_fixed_width_records(
    handle: FileHandle,
    spec: FixedWidthLayout,
    *,
    cast_values: bool = True,
    table: str | None = None,
) -> Generator[dict[str, Any] | RecordFailure, None, None]:
    """Yield one dict per non-blank record, or one `RecordFailure` and stop.

    The one fixed-width parser and the one place the file is opened. The open
    happens here, eagerly, so a missing path or a directory raises at the call;
    the generator closes the file. It never raises for bad data, so no exception
    is created in a frame that holds file content. `cast_values=False` is the framing
    pass for counting: decode, blank, short and overlong checks, no casts, and
    each record is an empty dict. `table` names the config table: a pass that reaches the end of
    the file hands `note_spread` the count of lines of another length than the first.
    """
    # Binary, one physical line per read: a text-mode reader decodes ahead in
    # ~8 KB chunks, so a capped read could fail on bytes past the cap and a
    # decode error could not name its real line.
    fh = handle.open_binary(open)
    records = _records(fh, handle.display, spec, cast_values, table)
    next(records)  # prime: an unstarted generator would skip its `finally` on close()
    # Only the priming yield is None, and it was just consumed.
    return cast(Generator[dict[str, Any] | RecordFailure, None, None], records)


def _records(
    fh: BinaryIO, path: str, spec: FixedWidthLayout, cast_values: bool, table: str | None
) -> Generator[dict[str, Any] | RecordFailure | None, None, None]:
    rendered = _render_path(path)
    line_no = 0
    # `exact_record_width` unset: a character outside the columns must be a space, and lines of
    # another length are counted. True adds the exact length in `_frame_failure`; False skips both.
    outside = _outside_ranges(spec) if spec.exact_record_width is not False else None
    lengths = _Lengths() if spec.exact_record_width is None else None
    try:
        yield None
        while True:
            raw_bytes = fh.readline()
            if raw_bytes == b"":
                if lengths is not None:
                    if (failure := lengths.byte_positions(rendered)) is not None:
                        yield failure
                        return
                    note_spread(table, lengths.spread())
                return  # EOF
            line_no += 1
            line = _decode_line(raw_bytes)
            del raw_bytes
            if line is None:
                message = (
                    f"{rendered}: line {line_no}: not valid UTF-8 text. Save the file as UTF-8."
                )
                yield RecordFailure(message, line=line_no)
                return
            if line == "":
                continue
            failure = _frame_failure(line, spec, rendered, line_no)
            if failure is None and outside is not None:
                failure = _outside_failure(line, outside, rendered, line_no)
            if failure is None and lengths is not None:
                lengths.see(line, line_no)
            row: dict[str, Any] | None = {}
            if failure is None and cast_values:
                row, failure = _parse_line(line, spec, path, line_no)
            del line
            if failure is not None:
                yield failure
                return
            yield row
            del row
    finally:
        fh.close()


def _collect_records(
    parser: Iterator[dict[str, Any] | RecordFailure], max_records: int | None
) -> tuple[list[dict[str, Any]] | None, RecordFailure | None]:
    """Consume up to `max_records` records from an open parser: `(records, None)`, or
    `(None, failure)`. Reads no record past the cap and leaves the parser open, so a caller can
    take the next group from it; the caller closes it.

    On failure the partial list is cleared before returning, so the caller
    raises from a frame that holds no parsed record.
    """
    records: list[dict[str, Any]] = []
    while max_records is None or len(records) < max_records:
        item = next(parser, None)
        if item is None:
            break
        if isinstance(item, RecordFailure):
            records.clear()
            return None, item
        records.append(item)
    return records, None


def _raise_failure(failure: RecordFailure, table: str | None = None) -> NoReturn:
    """Raise the typed parse error for `failure`, from a frame holding no file data."""
    error = failure.kind(failure.message)
    error.line, error.column = failure.line, failure.column
    error.expected_length, error.found_length = failure.expected_length, failure.found_length
    if table is not None:
        error.table = name_text(table)
    raise error


def read_fixed_width_handle(
    handle: FileHandle,
    layout: FixedWidthLayout | dict[str, Any],
    *,
    max_records: int | None = None,
    table: str | None = None,
) -> pd.DataFrame:
    """`read_fixed_width` over a handle the caller's policy already authorized.
    `table` is the config table a parse error names."""
    spec = _resolve_layout(layout, path=handle.display)

    parser = iter_fixed_width_records(handle, spec, table=table)
    try:
        records, failure = _collect_records(parser, max_records)
    finally:
        parser.close()
    if failure is not None:
        # Raised after the collector returned: this frame holds no line, value or
        # parsed record, so nothing reachable from the exception carries file content.
        _raise_failure(failure, table)
    if records is None:  # pragma: no cover - the collector returns one or the other
        raise RuntimeError("fixed-width parser returned neither records nor a failure")

    if not records:
        return _empty_frame(spec)
    column_names = [column.name for column in spec.columns]
    return pd.DataFrame.from_records(records, columns=column_names)


def count_fixed_width_records(
    handle: FileHandle, layout: FixedWidthLayout | dict[str, Any], *, table: str | None = None
) -> int:
    """Number of non-blank records, from one framing pass of the shared parser.

    Blank lines are skipped and a missing final newline is fine. Casts are not
    run, so a bad value does not fail the count; a bad frame (not UTF-8, short,
    overlong) raises the same value-free parse error a full read would.
    """
    # A missing file or a directory is reported before the layout is validated.
    if stat.S_ISDIR(handle.stat().st_mode):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), handle.display)
    spec = _resolve_layout(layout, path=handle.display)
    count, failure = _count_records(handle, spec, table)
    if failure is not None:
        _raise_failure(failure, table)
    return count or 0


def _count_records(
    handle: FileHandle, spec: FixedWidthLayout, table: str | None
) -> tuple[int | None, RecordFailure | None]:
    count = 0
    parser = iter_fixed_width_records(handle, spec, cast_values=False, table=table)
    try:
        for item in parser:
            if isinstance(item, RecordFailure):
                return None, item
            count += 1
    finally:
        parser.close()
    return count, None


__all__ = [
    "LAYOUT_ARROW_TYPES",
    "RecordFailure",
    "count_fixed_width_records",
    "iter_fixed_width_records",
    "layout_arrow_schema",
    "read_fixed_width",
]
