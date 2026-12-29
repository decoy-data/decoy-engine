"""The one reader for CSV sources.

`read_csv_source` (public) and `CsvFileSource` (profile, validate, compile) both read through
`_read_csv_rows`, so there is one copy of the headerless width scan in the engine.

With a header, `io.csv_widths` counts the fields of each record in the stream pandas reads and
refuses a record with more fields than the header. A shorter one passes: its last columns are empty.
pandas cannot fail closed on a headerless file whose rows disagree with `column_names` either: it
pads a short row, and drops or shifts a long one. So a headerless read first checks the field count
of each consumed record with the stdlib `csv` parser, then reads by position and assigns the names.

The scan agrees with pandas on line boundaries and quoting for every file it admits:

- `utf-8-sig` strips the BOM pandas strips, and the stdlib field-size cap is lifted there.
- A line is skipped only when it is empty or one whitespace-only field with no delimiter,
  which is what pandas' `skip_blank_lines` does.
- A NUL byte and a lone CR are refused outright, with a header or without. The two parsers
  treat them differently, so no sanitizing keeps them in agreement. Only LF and CRLF endings
  are reconcilable. One byte guard (`_csv_guard`) makes the decision for a headerless
  scan and for the pandas read of a headed file, over the bytes they consume, read-ahead included.
- They can still disagree within a line, for example an unterminated quote (`1,2,"3`), which
  `csv` tolerates and pandas rejects. The pandas read and the `shape[1]` backstop refuse it with
  the same coded error.
- A line whose only field is quoted-empty (`""`), quoted-whitespace or a non-breaking space
  is blank to the scan, while pandas keeps it as a row with that value in its first column.

Every refusal is a `PipelineValidationError` with a registered code, built by `source_refusal`:
`<code>: source <table> <detail>`. The detail names the line and the counts, never a cell
value, a path or a file name, and the library error is never chained.
"""

from __future__ import annotations

import csv
import dataclasses
import io
import os
import stat
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any, BinaryIO, cast, overload

import pandas as pd

from decoy_engine import fileaccess
from decoy_engine._lexeme import LEXEME_KEY, cells_from_bytes, pandas_lexeme_kwargs, text_with_nulls
from decoy_engine._safe_text import SafeText
from decoy_engine.config._csv_dialect import CSV_DIALECT_DEFAULTS, CsvDialect, csv_dialect_problem
from decoy_engine.errors import ConfigError, PipelineValidationError
from decoy_engine.fileaccess import FileAccess, FileHandle, FileRequest, FileRole
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io.csv_bytes import GuardedBytes, Refusal, Watch
from decoy_engine.io.csv_widths import RecordWidths, is_blank_record, takes_c_parser
from decoy_engine.io.number_text import LongExponentWatch
from decoy_engine.profile._csv_columns import (
    ColumnTypes,
    _declared_dtype,
    _name_position,
    _positional_lexemes,
    _projection,
    _shaped,
    _with_dates,
    _zero_rows,
)
from decoy_engine.profile._csv_decode import csv_compression, csv_is_compressed, refusing
from decoy_engine.profile._csv_guard import GuardedHandle, passes_through
from decoy_engine.profile._csv_numbers import typed_chunks, typed_frame
from decoy_engine.validation_result import CODES

if TYPE_CHECKING:
    import _csv

OpenHandle = Callable[[], FileHandle]
_PARSER_ERRORS = pandas_adapter.PARSER_ERRORS


# A header file holds one record of names; anything larger is not one.
_HEADER_FILE_MAX_BYTES = 1 << 20


@fileaccess.entry_point
def resolve_csv_dialect(
    descriptor: Mapping[str, Any],
    *,
    table: str = "source",
    file_access: FileAccess | None = None,
) -> CsvDialect:
    """The `CsvDialect` a validated source descriptor declares.

    The only place in the engine that reads the dialect keys of a descriptor. Without `has_header`
    (`PipelineConfig` requires it for csv) this raises `ConfigError` before any IO. A
    `column_names_file` is read here, under the bound file-access policy, and gives the same
    dialect as the same names written inline.
    """
    has_header = descriptor.get("has_header")
    if not isinstance(has_header, bool):
        raise ConfigError(
            SafeText.const(
                "resolve_csv_dialect: has_header must be true or false; "
                "validate the descriptor with PipelineConfig first"
            )
        )
    names_file = descriptor.get("column_names_file")
    if names_file is None:
        # Only the keys present are passed, so `CsvDialect`'s field defaults are the one home
        # of the defaults and `CsvDialect` alone validates and normalizes the values.
        present = {
            f.name: descriptor[f.name]
            for f in dataclasses.fields(CsvDialect)
            if f.name in descriptor
        }
        return CsvDialect(**present)
    delimiter = descriptor.get("delimiter", CSV_DIALECT_DEFAULTS.delimiter)
    problem = csv_dialect_problem(
        has_header, descriptor.get("column_names"), delimiter, column_names_file=names_file
    )
    if problem is not None:
        raise ConfigError(f"CsvDialect: {problem}")
    names = resolve_column_names_file(names_file, delimiter=delimiter, table=table)
    return CsvDialect(False, names, delimiter, descriptor.get(LEXEME_KEY) or ())


def resolve_column_names_file(path: str, *, delimiter: str, table: str) -> tuple[str, ...]:
    """The names in a one-record header file, read like a data file's header row.

    Runs under the policy `resolve_csv_dialect` bound. Names are not stripped. Every refusal
    is `column_names_file_invalid` with a fixed phrase, raised outside any `except` block.
    """
    failure: str | None = None
    data = b""
    try:
        data = fileaccess.read_checked(
            FileRole.SOURCE,
            path,
            f"sources.{table}.column_names_file",
            check=_header_file_check(table),
        )
    except OSError as exc:
        if fileaccess.keeps_class(exc):
            raise
        failure = "not found" if isinstance(exc, FileNotFoundError) else "not readable"
    if failure is None and len(data) > _HEADER_FILE_MAX_BYTES:
        failure = "too large"  # the file grew after the `fstat` check
    if failure is not None:
        raise _names_file_refusal(table, failure)
    records: list[list[str]] = []
    try:
        guard = GuardedBytes(
            lambda: io.BytesIO(data),
            lambda: _names_file_refusal(table, "NUL byte"),
            lambda: _names_file_refusal(table, "lone carriage return"),
        )
        text = io.TextIOWrapper(cast("BinaryIO", guard), encoding="utf-8-sig", newline="")
        reader = _record_reader(text, delimiter)
        records = [record for record in reader if not is_blank_record(record)]
    except UnicodeDecodeError:
        failure = "not UTF-8 text"
    if failure is None and not records:
        failure = "empty"
    if failure is None and len(records) > 1:
        failure = "more than one record"
    if failure is not None:
        raise _names_file_refusal(table, failure)
    names = records[0]
    problem = csv_dialect_problem(False, names, delimiter)
    if problem is not None:
        # `csv_dialect_problem` decides; the position only says where.
        raise _names_file_refusal(table, _name_position(names) or "not readable")
    return tuple(names)


def _header_file_check(table: str) -> Callable[[os.stat_result], None]:
    def check(info: os.stat_result) -> None:
        if not stat.S_ISREG(info.st_mode):
            raise _names_file_refusal(table, "not readable")
        if info.st_size > _HEADER_FILE_MAX_BYTES:
            raise _names_file_refusal(table, "too large")

    return check


def _names_file_refusal(table: str, phrase: str) -> PipelineValidationError:
    return source_refusal(
        CODES.SOURCE_FILE_COLUMN_NAMES_FILE_INVALID,
        table,
        f"column_names_file is not a one-record header file ({phrase})",
    )


def source_refusal(code: str, table: str, detail: str) -> PipelineValidationError:
    """The one constructor of this module's refusals: coded, names the table, no value."""
    return PipelineValidationError(f"{code}: source {table} {detail}", code=code)


def _record_reader(text: Iterable[str], delimiter: str) -> _csv.Reader:
    """The engine's one `csv.reader`, over text that went through the byte guard."""
    return csv.reader(text, delimiter=delimiter)


_NUL_DETAIL = "contains a NUL byte, which is not valid in a text delimited file"
_LONE_CR_DETAIL = "contains a lone carriage return (only LF and CRLF line endings are supported)"


def byte_refusals(table: str) -> tuple[Refusal, Refusal]:
    """The one mapping of the byte guard's two refusals to codes: (NUL, lone CR)."""
    return (
        lambda: source_refusal(CODES.SOURCE_FILE_NUL_BYTE, table, _NUL_DETAIL),
        lambda: source_refusal(CODES.SOURCE_FILE_LONE_CR, table, _LONE_CR_DETAIL),
    )


def header_widths(table: str, delimiter: str, rows: int | None) -> RecordWidths:
    """A fresh width check for one read (of `rows` records at most) of a CSV with a header."""

    def refuse(detail: str) -> PipelineValidationError:
        return source_refusal(CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH, table, detail)

    return RecordWidths(delimiter, refuse, _record_reader, rows)


def _guarded(
    open_handle: OpenHandle,
    compression: str | None,
    table: str,
    watch: Watch | None = None,
    widths: Callable[[], RecordWidths] | None = None,
) -> GuardedHandle:
    """The one byte guard of this module, with the one mapping of its two refusals to codes. For a
    file with a header, `widths` makes the check of the fields of each record."""
    check = None if widths is None else widths()
    return GuardedHandle(open_handle, compression, *byte_refusals(table), watch, check)


def _scan_record_widths(
    open_handle: OpenHandle,
    dialect: CsvDialect,
    *,
    table: str,
    nrows: int | None,
    compression: str | None = "infer",
    watch: LongExponentWatch | None = None,
) -> int:
    """Refuse when a consumed record's field count differs from the declared names.

    Scans only the records the read consumes (`nrows`), so a bounded sample does not walk a
    huge file. Returns the blank records among them.
    """
    expected = len(dialect.column_names or ())
    consumed = blank = 0

    def note(piece: bytes) -> bool:
        return watch is not None and watch.note(piece) and False  # the scan reads to its end

    with _guarded(open_handle, compression, table, note) as guarded:
        reader = _record_reader(guarded.text("utf-8-sig"), dialect.delimiter)
        for record in reader:
            if is_blank_record(record):
                blank += 1
                continue
            if len(record) != expected:
                raise source_refusal(
                    CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
                    table,
                    f"line {reader.line_num} has {len(record)} fields "
                    f"but column_names declares {expected}",
                )
            consumed += 1
            if nrows is not None and consumed >= nrows:
                break
    if consumed == 0:
        raise source_refusal(
            CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
            table,
            f"has no data rows to read against its {expected} declared column_names",
        )
    return blank


def _unreadable(table: str, expected: int) -> PipelineValidationError:
    return source_refusal(
        CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
        table,
        f"could not be read against its {expected} declared column_names",
    )


def _named(frame: pd.DataFrame, names: list[str], table: str) -> pd.DataFrame:
    """Assign the declared names; backstop for a parser/scan disagreement on field count.

    `names` are the names of the columns the read kept, in file order."""
    if frame.shape[1] != len(names):
        raise source_refusal(
            CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
            table,
            f"parsed to {frame.shape[1]} columns against its {len(names)} declared column_names",
        )
    frame.columns = names
    return frame


def _read_whole(
    open_handle: OpenHandle,
    kwargs: dict[str, Any],
    names: list[str] | None,
    table: str,
    kept: list[str] | None = None,
    passes: Callable[[Exception], bool] | None = None,
) -> pd.DataFrame:
    # Headerless, the adapter lets a pandas parser error through a strict policy (its text can
    # carry a cell) and it is replaced here by the coded refusal. With a header the plain adapter
    # maps it to a read error, and the ambient policy keeps the library error as before.
    read = pandas_adapter.read_csv if names is None else pandas_adapter.read_csv_parser_errors
    failed = False
    try:
        with open_handle() as handle:
            frame = read(handle, decoder_passthrough=passes, **kwargs)
    except _PARSER_ERRORS:
        if names is None:
            raise
        failed = True  # raised below, outside the except block, so nothing is chained
    if failed:
        raise _unreadable(table, len(names or ()))
    return frame if names is None else _named(frame, kept or names, table)


def _read_chunks(
    open_handle: OpenHandle,
    kwargs: dict[str, Any],
    names: list[str] | None,
    table: str,
    kept: list[str] | None = None,
    passes: Callable[[Exception], bool] | None = None,
) -> Iterator[pd.DataFrame]:
    read = (
        pandas_adapter.read_csv_chunks
        if names is None
        else pandas_adapter.read_csv_chunks_parser_errors
    )
    failed = False
    try:
        with open_handle() as handle:
            for chunk in read(handle, decoder_passthrough=passes, **kwargs):
                yield chunk if names is None else _named(chunk, kept or names, table)
    except _PARSER_ERRORS:
        if names is None:
            raise
        failed = True
    if failed:
        raise _unreadable(table, len(names or ()))


def _read_csv_rows(
    open_handle: OpenHandle,
    dialect: CsvDialect,
    *,
    table: str,
    refuse_decoder: bool = True,
    **options: Any,
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """`_read_rows` with a decoder failure replaced by the one coded refusal: every CSV read goes
    through here. `refuse_decoder=False` is the bytes seam, which keeps `FileAccessReadError`."""
    call = partial(_read_rows, open_handle, dialect, table=table, refuse_decoder=refuse_decoder)
    return refusing(table, lambda: call(**options)) if refuse_decoder else call(**options)


def _read_rows(
    open_handle: OpenHandle,
    dialect: CsvDialect,
    *,
    table: str,
    nrows: int | None = None,
    chunksize: int | None = None,
    dtype: type[str] | None = None,
    columns: Sequence[str] | int | None = None,
    exact_text: bool = False,
    column_types: ColumnTypes | None = None,
    compression: str | None,
    refuse_decoder: bool = True,
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """The shared core: one frame, or an iterator of frames when `chunksize` is set.
    Converter keys are built here, once: by name with a header, by position headerless (pandas
    ignores a name key when `header=None`). A headerless read scans the whole file (or `nrows`
    records) at the call; `nrows=0` skips the scan and the parse. With a header, pandas reads the
    guarded stream, so `nrows=0` still refuses a NUL in the header. The per-chunk width check is a
    backstop for a parser disagreement.
    """
    c_parser = takes_c_parser(dialect.delimiter)
    declared, nulls = dialect.lexeme_columns, None
    if declared and dtype and not exact_text:
        # pandas takes no converter beside a dtype: read exact text, then find the nulls.
        declared, nulls, exact_text = (), partial(text_with_nulls, declared=declared), True
    elif declared and not c_parser:
        nulls = partial(cells_from_bytes, declared=declared)
    kept: list[str] | None = None
    read_opts: dict[str, Any]
    use: dict[str, Any] = {}
    if columns is not None:
        use, kept, columns = _projection(dialect, columns)
    reading: OpenHandle = open_handle
    names = None if dialect.has_header else list(dialect.column_names or ())
    typed = _declared_dtype(
        column_types, names, dtype, exact_text=exact_text, whole=chunksize is None
    )
    watch = None if typed is str else LongExponentWatch(dialect.delimiter)
    if names is None:
        # pandas reads the guarded, decompressed stream: the checks see each byte it consumes.
        widths = partial(header_widths, table, dialect.delimiter, nrows)
        reading = partial(_guarded, open_handle, compression, table, widths=widths)  # type: ignore[assignment]
        read_opts = pandas_lexeme_kwargs(declared, c_parser=c_parser)
    else:
        if nrows == 0:
            # No record is consumed, so none is scanned or tokenized: a malformed file reads
            # as the empty frame under every policy.
            return _zero_rows(
                open_handle,
                names if columns is None else list(columns),
                chunked=chunksize is not None,
            )
        # pandas opens the file itself here, so this scan is what sees the bytes first.
        blank = _scan_record_widths(
            open_handle, dialect, table=table, nrows=nrows, compression=compression, watch=watch
        )
        if nrows is not None and not c_parser:
            nrows += blank  # that parser counts a blank record as a row it was asked for
        read_opts = {"header": None, **_positional_lexemes(declared, names, c_parser)}
    passes = passes_through(headed=dialect.has_header, refuse_decoder=refuse_decoder)
    kwargs: dict[str, Any] = {"sep": dialect.delimiter, "dtype": typed, **read_opts, **use}
    if dialect.has_header:
        kwargs["compression"] = None  # the guarded stream is already decompressed
    elif compression != "infer":
        kwargs["compression"] = compression
    if exact_text:
        kwargs |= {"keep_default_na": False, "na_filter": False}
    if nrows is not None:
        kwargs["nrows"] = nrows

    def read(seen: LongExponentWatch | None, **options: Any) -> Any:
        source = reading
        if seen and dialect.has_header:
            source = partial(reading, watch=seen.note)  # type: ignore[call-arg]
        merged = {**kwargs, **options}
        if column_types and isinstance(options.get("dtype"), dict):
            merged["dtype"] = typed | options["dtype"]
        run: Callable[..., Any] = _read_chunks if merged.get("chunksize") else _read_whole
        return run(source, merged, names, table, kept, passes)

    key: Callable[[str], Any] = names.index if names else str  # headerless: by position
    if chunksize is None:
        frame = typed_frame(read, watch, declared, key) if watch else read(None)
        if column_types:
            frame = _with_dates(frame, column_types, use)
        return _shaped(frame, columns, nulls)
    if dialect.has_header:
        with open_handle() as handle:  # a missing or denied file fails at the call, as headerless
            handle.stat()
    kwargs["chunksize"] = chunksize
    chunks = typed_chunks(read, watch, declared, key) if watch else read(None)
    return _shaped(chunks, columns, nulls)


@overload
def read_csv_source(
    path: str | os.PathLike[str],
    dialect: CsvDialect,
    *,
    table: str,
    dtype: type[str] | None = ...,
    nrows: int | None = ...,
    chunksize: None = ...,
    file_access: FileAccess | None = ...,
    field_key: str = ...,
    columns: Sequence[str] | int | None = ...,
    compression: str | None = ...,
    exact_text: bool = ...,
    column_types: ColumnTypes | None = ...,
) -> pd.DataFrame: ...


@overload
def read_csv_source(
    path: str | os.PathLike[str],
    dialect: CsvDialect,
    *,
    table: str,
    dtype: type[str] | None = ...,
    nrows: int | None = ...,
    chunksize: int,
    file_access: FileAccess | None = ...,
    field_key: str = ...,
    columns: Sequence[str] | int | None = ...,
    compression: str | None = ...,
    exact_text: bool = ...,
    column_types: ColumnTypes | None = ...,
) -> Iterator[pd.DataFrame]: ...


@fileaccess.entry_point
def read_csv_source(
    path: str | os.PathLike[str],
    dialect: CsvDialect,
    *,
    table: str,
    dtype: type[str] | None = None,
    nrows: int | None = None,
    chunksize: int | None = None,
    file_access: FileAccess | None = None,
    field_key: str = "source.path",
    columns: Sequence[str] | int | None = None,
    compression: str | None = "infer",
    exact_text: bool = False,
    column_types: ColumnTypes | None = None,
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """Read the CSV file at `path` under `dialect`.

    `dtype=None` lets pandas infer (what profiling uses); `dtype=str` reads every cell as
    text (the CLI run contract). With the default dialect and `dtype=str` the frame equals
    `pd.read_csv(path, dtype=str)`. A headerless file is width-checked first: a wrong field
    count, no data rows, a NUL byte, a lone CR or a parser disagreement raises
    `PipelineValidationError` with a registered code and a value-free message that starts
    with the code and names `table`.

    With `chunksize` the whole-file scan runs at the call (it raises there) and the result
    is an iterator of frames of at most `chunksize` rows, bound to the call's file-access
    policy. A parser disagreement the scan cannot see (an unterminated quote) surfaces on
    the step that reads it.

    `compression` is pandas' own argument. The default infers from `path`, the declared name,
    before pandas sees the handle: a rooted policy hands pandas a descriptor path with no suffix,
    so pandas could not infer it there. A caller that knows the format says so.

    `columns` parses only the named columns and returns every frame or chunk with exactly them, in
    the order given; a number `n` parses the first n. A name the file lacks, here or below, or a
    repeated name, is a `ValueError` that quotes no name. A headerless file maps the names onto
    `column_names`.
    `exact_text` reads every cell as the text it is, `NA` and an empty field too. `column_types` (`{"zip": str, "day": date}`)
    declares columns of a whole read with `dtype=None`: text, or dates by the rule of pandas'
    `parse_dates` (a column with a cell that is no date stays text). A repeated name means the
    first of its columns, and the others are text, as with the `dtype` of pandas.
    """
    if chunksize is not None and (not isinstance(chunksize, int) or chunksize < 1):
        raise ValueError("read_csv_source: chunksize must be a positive integer")
    access = fileaccess.current()
    request = FileRequest(FileRole.SOURCE, "read", str(path), field_key)

    def open_handle() -> FileHandle:
        return access.open_read(request)

    return _read_csv_rows(
        open_handle,
        dialect,
        table=table,
        nrows=nrows,
        chunksize=chunksize,
        dtype=dtype,
        columns=columns,
        compression=csv_compression(path) if compression == "infer" else compression,
        exact_text=exact_text,
        column_types=column_types,
    )


def read_csv_bytes(
    raw: bytes,
    *,
    table: str,
    field_key: str = "lookup.file",
    **options: Any,
) -> pd.DataFrame:
    """Parse CSV bytes the caller already holds.

    With no option every cell is exact text. `dtype`, `exact_text` and `column_types` mean what
    they mean for `read_csv_source`; `columns` and `compression` are not taken here.

    The one bytes seam of the CSV reader (a pinned lookup file is read once through the file
    policy, then parsed from the plan's bytes with no second open). One fixed dialect: comma
    delimiter, a header row, UTF-8 (a BOM is stripped). It goes through `_read_csv_rows` over a `MemoryHandle`, so it shares the reader's
    parse and its strict failure handling: a malformed file raises `FileAccessReadError` naming
    only `field_key`, never a cell. `table` names the source in any `PipelineValidationError`.
    """
    if not options.keys() <= {"dtype", "exact_text", "column_types"}:
        raise TypeError("read_csv_bytes: takes only dtype, exact_text and column_types")
    handle = MemoryHandle(raw, field_key)
    frame = _read_csv_rows(
        lambda: handle,
        CsvDialect(),
        table=table,
        compression=None,
        refuse_decoder=False,
        **(options or {"exact_text": True}),
    )
    assert isinstance(frame, pd.DataFrame)  # noqa: S101 - chunksize is None
    return frame


__all__ = [
    "CsvDialect",
    "csv_compression",
    "csv_is_compressed",
    "read_csv_bytes",
    "read_csv_source",
    "resolve_csv_dialect",
]
