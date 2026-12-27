"""Bounded S3 / GCS `ProfileSource` readers.

Pattern: HTTP ranged reads + Parquet footer metadata (Apache Arrow / AWS S3
GetObject Range / GCS objects.get Range; all vendor-standard). Every read is a
byte range pinned to the version seen with the size (S3 `IfMatch` on the HEAD
ETag, GCS `ifGenerationMatch`), so a Parquet footer + one Arrow batch, a CSV's
first `<= sample_rows` rows, or a whole frame streamed in pieces never asks for
the whole object in one response and never mixes two versions of it -- the
cloud analogue of the local footer/`nrows` readers in `_readers.py`.

Companion to `profile/_readers.py`. The engine never sees raw secrets:
`credentials_ref` is opaque and the SDKs walk their default credential chain.
Error bodies are wrapped so the raw SDK exception string (which can carry
endpoint URLs / request metadata) never reaches job logs, preserving the QA-7
F2 hygiene the eager loaders established.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from functools import partial
from typing import Any, BinaryIO, cast

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._lexeme import LEXEME_KEY, pandas_lexeme_kwargs
from decoy_engine.connectors import _clients
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.fileaccess.adapters.memory import StreamHandle
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.io.csv_bytes import ByteVet, GuardedBytes, Watch
from decoy_engine.io.number_text import LongExponentWatch
from decoy_engine.profile._cloud_ranges import (
    _RANGE_PIECE_BYTES,
    Fetch,
    _fetch_span,
    _RangeFileReader,
)
from decoy_engine.profile._csv_guard import is_guard_signal
from decoy_engine.profile._csv_numbers import text_columns, typed_frame
from decoy_engine.profile._csv_reader import byte_refusals
from decoy_engine.profile._readers import (
    PROOF_READ_ERRORS,
    ProfileSource,
    RowCount,
    estimate_csv_rows,
)
from decoy_engine.profile.arrow import head_table_from_batches, sample_table_frame
from decoy_engine.reasons import connector as _connector_reasons
from decoy_engine.sdk import PermanentError

# One ranged read big enough to cover a CSV header + a bounded sample on a
# typical object, while still being a tiny fraction of a large file. read_csv
# drops a truncated trailing line, so an over-read never corrupts the sample.
_CSV_SAMPLE_WINDOW_BYTES = 1 << 20  # 1 MiB
# Rows to parse from the window when only the schema (column set + dtypes) is
# needed; bounded so schema inference never depends on the full window.
_CSV_ESTIMATE_ROWS = 1_000
# A sample stops here: one huge quoted row must not pull a whole object into memory.
_CSV_SAMPLE_MAX_BYTES = 64 << 20
# `to_frame` Parquet batches this many rows: fewer, larger chunks make the Arrow-to-pandas copy
# cheaper than the 65,536-row default and stay inside one row group's decode.
_PARQUET_FRAME_BATCH_ROWS = 1 << 20
# CSV `to_frame` streams the object to pandas in pieces this size.
_CSV_STREAM_PIECE_BYTES = 1 << 20


class SampleWindowExceeded(PermanentError):  # noqa: N818 - coded condition
    """The sample rows were not within `_CSV_SAMPLE_MAX_BYTES` of a larger object."""

    code = _connector_reasons.SAMPLE_WINDOW_EXCEEDED

    def __init__(self) -> None:
        super().__init__(
            "The CSV sample rows were not found within the 64 MiB sample read limit; "
            "profile a local copy of the object instead.",
            kind="rejected",
        )


def _parquet(size: int, fetch: Fetch, provider: str) -> tuple[StreamHandle, pq.ParquetFile]:
    stream = pa.PythonFile(
        _RangeFileReader(size, fetch, provider, piece=_RANGE_PIECE_BYTES), mode="r"
    )
    handle = StreamHandle(stream, provider)
    # pre_buffer=False: one request per column chunk, never a coalesced row-group read.
    return handle, arrow_adapter.parquet_file(handle, pre_buffer=False)


def _read_parquet_row_count(size: int, fetch: Fetch, provider: str) -> RowCount:
    return RowCount(_parquet(size, fetch, provider)[1].metadata.num_rows, exact=True)


def _read_parquet_schema(size: int, fetch: Fetch, provider: str) -> pa.Schema:
    return _parquet(size, fetch, provider)[1].schema_arrow


def _read_parquet_sample_frame(
    size: int, fetch: Fetch, provider: str, sample_rows: int
) -> pd.DataFrame:
    """The bounded sample as a frame. The Arrow-to-pandas conversion runs inside the strict read
    guard, so a cell's text from a failed conversion is scrubbed and the coded refusal for a
    column pandas cannot hold passes unchanged."""
    handle, pf = _parquet(size, fetch, provider)
    schema = pf.schema_arrow
    return arrow_adapter.collect_batches(
        handle,
        pf,
        lambda b: sample_table_frame(head_table_from_batches(b, sample_rows, schema)),
        batch_size=sample_rows,
    )


def _read_parquet_sample(size: int, fetch: Fetch, provider: str, sample_rows: int) -> pa.Table:
    """The bounded sample as an Arrow table, with no pandas conversion."""
    handle, pf = _parquet(size, fetch, provider)
    schema = pf.schema_arrow
    return arrow_adapter.collect_batches(
        handle,
        pf,
        lambda b: head_table_from_batches(b, sample_rows, schema),
        batch_size=sample_rows,
    )


def _read_parquet_frame(size: int, fetch: Fetch, provider: str) -> pd.DataFrame:
    """The object as `pd.read_parquet` gives it, one column chunk per request. The schema keeps
    the pandas metadata (index, categoricals, timezones) and a file with no row groups valid."""
    handle, pf = _parquet(size, fetch, provider)
    convert = partial(
        arrow_to_frame, on_unrepresentable=source_column_unrepresentable(), widen=True
    )
    # The conversion and the `attrs` step run inside the strict read guard: its coded refusal
    # for a column pandas cannot hold passes unchanged, and any other failure is scrubbed.
    return arrow_adapter.collect_batches(
        handle,
        pf,
        lambda b: arrow_adapter.parquet_table_to_pandas(
            pa.Table.from_batches(b, schema=pf.schema_arrow), convert
        ),
        batch_size=_PARQUET_FRAME_BATCH_ROWS,
    )


def _read_csv_frame(
    size: int,
    fetch: Fetch,
    provider: str,
    lexeme_columns: Any,
    watch: Watch | None = None,
    **options: Any,
) -> pd.DataFrame:
    raw = _RangeFileReader(size, fetch, provider, piece=_CSV_STREAM_PIECE_BYTES)
    guarded = GuardedBytes(
        lambda: io.BufferedReader(raw, _CSV_STREAM_PIECE_BYTES), *byte_refusals(provider), watch
    )
    options = {**pandas_lexeme_kwargs(lexeme_columns), **options}
    with StreamHandle(cast("BinaryIO", guarded), provider) as handle:
        # The strict handle turns any stream error into a read error; the two byte refusals
        # are the coded answer for a bad object, so they cross it unchanged. So does the signal
        # that a second read is needed.
        return pandas_adapter.read_csv(handle, decoder_passthrough=is_guard_signal, **options)


def _typed_csv_frame(size: int, fetch: Fetch, provider: str, lexeme_columns: Any) -> pd.DataFrame:
    read = partial(_read_csv_frame, size, fetch, provider, lexeme_columns)
    frame: pd.DataFrame = typed_frame(
        lambda: read(LongExponentWatch().refuse),
        lambda: [read(dtype=str, converters=None)],
        lambda found: read(dtype=found),
        exact=lexeme_columns or (),
    )
    return frame


def _leading_window(size: int, fetch: Fetch, provider: str) -> bytes:
    """The leading bytes of a CSV object for the row estimate and the schema, vetted.

    Every fetched byte goes through the byte guard before it is trimmed, counted or parsed.
    A window that is a prefix of a larger object is extended while it holds no line end (a
    header cut mid-name must not read as the header), within the sample byte limit. A trailing
    CR is decided by the one byte after the window.
    """
    if size <= 0:
        return b""
    vet = ByteVet(*byte_refusals(provider))
    buffer = b""
    window = _CSV_SAMPLE_WINDOW_BYTES
    while True:
        end = min(len(buffer) + window, size, _CSV_SAMPLE_MAX_BYTES)
        piece = _fetch_span(fetch, len(buffer), end - 1, provider)
        vet.feed(piece)
        buffer += piece
        if len(buffer) >= size:
            vet.end()
            return buffer
        if b"\n" in buffer:
            if buffer.endswith(b"\r"):
                # One byte decides the CR. It is vetted only: the window stays as it was, so a
                # CRLF on the boundary changes neither the rows read nor the budget.
                vet.feed(_fetch_span(fetch, len(buffer), len(buffer), provider))
            return buffer
        if len(buffer) >= _CSV_SAMPLE_MAX_BYTES:
            raise SampleWindowExceeded()
        window *= 2


def _csv_row_count_from_window(size: int, window: bytes) -> RowCount:
    """Estimate CSV rows from the object size and a leading byte window.

    Splits the window into header + data lines to measure mean row width, then
    scales to the full object size. Mirrors the local CSV estimate so cloud and
    local CSV counts are flagged and computed the same way.
    """
    lines = window.split(b"\n")
    if not lines:
        return RowCount(0, exact=False)
    header_bytes = len(lines[0]) + 1  # + the split-stripped newline
    # Drop the header and a possibly-truncated final fragment; keep whole lines.
    data_lines = [len(line) + 1 for line in lines[1:-1] if line]
    return estimate_csv_rows(size, header_bytes, data_lines)


def _csv_sample_from_window(
    window: bytes, size: int, sample_rows: int, lexeme_columns: Any = None
) -> pd.DataFrame:
    """Parse up to `sample_rows` rows from a leading CSV byte window.

    If the window is a prefix of a larger object it may end mid-row; the last
    fragment is dropped before parsing so `read_csv` never sees a torn line.
    The parser settings are the ones `main` used: `low_memory=False` would hold a wide window's
    whole token table at once. A column that mixes numbers and text across parser chunks comes
    back as objects of both kinds; `_csv_schema_from_window` settles its type.

    A `UnicodeDecodeError` holds the input bytes in its arguments, so it leaves as a new one
    with none (the proof read still tells it apart from a parse failure by type).
    """
    if len(window) < size:
        # One copy up to the last newline (`BytesIO` shares a `bytes` object it is given).
        # Both callers hand over a prefix that holds a newline.
        window = window[: window.rfind(b"\n") + 1]
    watch = LongExponentWatch()
    watch.note(window)
    typed: dict[str, Any] = pandas_lexeme_kwargs(lexeme_columns)
    frame = pd.DataFrame()
    try:
        for options in [{"dtype": str}, typed] if watch.found else [typed]:
            frame = pd.read_csv(io.BytesIO(window), nrows=sample_rows, **options)
            if options is not typed:
                typed["dtype"] = text_columns([frame], lexeme_columns or ())
        return frame
    except UnicodeDecodeError:
        pass
    raise UnicodeDecodeError("utf-8", b"", 0, 1, "invalid byte sequence in the CSV window")


def _csv_schema_from_window(
    window: bytes, size: int, lexeme_columns: Any, provider: str
) -> pa.Schema:
    """The Arrow schema of a CSV's leading window.

    An object column whose non-null values are not all text (numbers and text from different
    parser chunks) is text, except a column of only booleans (True/False with NA), which stays boolean, as `low_memory=False` would have made it. The conversion is guarded:
    Arrow's error text names the cell it could not convert."""
    head = _csv_sample_from_window(window, size, _CSV_ESTIMATE_ROWS, lexeme_columns)
    for position, dtype in enumerate(head.dtypes):
        column = head.iloc[:, position]
        values = column.dropna()
        if (
            pd.api.types.is_object_dtype(dtype)
            and not values.map(lambda v: isinstance(v, str)).all()
            and not values.map(lambda v: isinstance(v, bool)).all()
        ):
            head.isetitem(position, column.where(column.isna(), column.astype(str)))
    return arrow_adapter.table_from_pandas(provider, head).schema


def _line_ends(data: bytes) -> int:
    """How many lines `data` ends: a bound on the rows in it. The bytes are vetted, so a line
    ends at an LF (alone or after a CR); a trailing CR is undecided and ends nothing yet."""
    return data.count(b"\n")


def _csv_rows_from_ranges(
    size: int,
    fetch: Fetch,
    n: int,
    provider: str,
    lexeme_columns: Any = None,
) -> pd.DataFrame:
    """The first `n` data rows of a CSV object, fewer only when the object has fewer.

    Fetches the first window, then ranged windows of doubling size appended to the buffer
    (a byte is never fetched twice), until the buffer cut at its last newline parses to
    `n + 1` rows or the buffer is the whole object. One row past `n` proves the `n`-th row
    was complete. A prefix that ends `n` lines or fewer cannot hold `n + 1` rows and is not
    parsed, so a sample that needs the whole object costs one parse, not one per window.
    A `ParserError` on a prefix may be a quoted field cut open at the last newline, so it
    fetches again; on the whole object it is raised as `to_frame` would.
    A ranged response shorter than asked means the object shrank or the store misbehaved;
    it raises `source_changed` rather than looping or returning a short frame. The bytes
    fetched stop at `_CSV_SAMPLE_MAX_BYTES`; rows not found by then on a larger object raise
    `SampleWindowExceeded`.
    """
    buffer = b""
    window = _CSV_SAMPLE_WINDOW_BYTES
    # Every fetched byte is vetted here, before the line count or the byte limit can skip a
    # parse. A CR at the end of the buffer waits for the next range; at the end of the object
    # it is refused.
    vet = ByteVet(*byte_refusals(provider))
    while True:
        end = min(len(buffer) + window, size, _CSV_SAMPLE_MAX_BYTES)
        if end > len(buffer):
            piece = _fetch_span(fetch, len(buffer), end - 1, provider)
            vet.feed(piece)
            buffer += piece
        whole = len(buffer) >= size
        if whole:
            vet.end()
        # Each row ends a line, so a prefix that ends `n` lines or fewer cannot hold row
        # `n + 1` and is not parsed: its frame would only be repeated by a later parse.
        if whole or _line_ends(buffer) > n:
            # An earlier window's frame is released before the next parse, so the peak is
            # one frame on top of the fetched bytes, not two.
            frame = None
            try:
                frame = _csv_sample_from_window(buffer, size, n + 1, lexeme_columns)
            except PROOF_READ_ERRORS:
                pass
            if frame is None:
                if whole:
                    # Row `n + 1` is on the object and does not parse: a row exists past `n`,
                    # which is all the proof asks. The `n` rows themselves must still parse,
                    # and an error there is raised as `to_frame` would. Read outside the
                    # `except` block so the first error is not left as the second's context.
                    return _csv_sample_from_window(buffer, size, n, lexeme_columns)
            elif len(frame) <= n:
                if whole:
                    return frame
            else:
                # Row `n + 1` only proved row `n` complete; the sample is parsed again from
                # `n` rows so that row cannot change a column's inferred type.
                frame = None
                return _csv_sample_from_window(buffer, size, n, lexeme_columns)
        if not whole and len(buffer) >= _CSV_SAMPLE_MAX_BYTES:
            raise SampleWindowExceeded()
        window *= 2


# ---------------------------------------------------------------------
# S3
# ---------------------------------------------------------------------


def _s3_for(descriptor: dict[str, Any]) -> Any:
    """A per-call S3 client from the shared factory (no shared global; QA Q1/Q10).

    Region and `endpoint_url` (MinIO/R2/moto) come from the descriptor; credentials come
    from the SDK default chain.
    """
    region = descriptor.get("region")
    endpoint_url = descriptor.get("endpoint_url")
    return _clients.s3_client(
        region=region if isinstance(region, str) and region else None,
        endpoint_url=endpoint_url if isinstance(endpoint_url, str) and endpoint_url else None,
        access_key_id=None,
        secret_access_key=None,
        single_request=False,
    )


def _s3_bind(descriptor: dict[str, Any]) -> tuple[int, Fetch]:
    """The object size and a `fetch` pinned to the ETag the same HEAD returned."""
    bucket = _require_str(descriptor, "bucket", "s3")
    key = _require_str(descriptor, "key", "s3")
    client = _s3_for(descriptor)
    head = _clients.s3_call(client.head_object, Bucket=bucket, Key=key)
    etag = head.get("ETag")
    if not isinstance(etag, str) or not etag:
        raise _clients.source_changed("S3")

    size = int(head["ContentLength"])

    def fetch(start: int, end_inclusive: int) -> bytes:
        return _s3_range(client, bucket, key, etag, size, start, end_inclusive)

    return size, fetch


def _s3_range(
    client: Any, bucket: str, key: str, etag: str, size: int, start: int, end_inclusive: int
) -> bytes:
    try:
        response = _clients.s3_call(
            client.get_object,
            Bucket=bucket,
            Key=key,
            Range=f"bytes={start}-{end_inclusive}",
            IfMatch=etag,
        )
        # Q17: draining .read() does not release the socket; close the body so the
        # connection returns to the pool (multi-range parquet reads reuse it).
        with response["Body"] as stream:
            # A store may ignore the range and send the whole object, or answer another range:
            # refuse before a byte of the body is read (the body is closed by the `with`).
            _clients.check_ranged_response(
                "S3",
                status=(response.get("ResponseMetadata") or {}).get("HTTPStatusCode", 0),
                content_range=response.get("ContentRange"),
                content_length=response.get("ContentLength"),
                start=start,
                end=end_inclusive,
                size=size,
            )
            return bytes(_clients.s3_call(stream.read, end_inclusive - start + 1))
    except PermanentError as exc:
        if exc.kind != "precondition_failed":
            raise
    # IfMatch failed: the object is a new version. Raised here so nothing chains.
    raise _clients.source_changed("S3")


class S3ParquetSource:
    """Bounded `ProfileSource` for an S3 Parquet object (footer + column chunk reads)."""

    def __init__(self, descriptor: dict[str, Any]) -> None:
        self._descriptor = descriptor
        _require_str(descriptor, "bucket", "s3")
        _require_str(descriptor, "key", "s3")

    def row_count(self) -> RowCount:
        return _read_parquet_row_count(*_s3_bind(self._descriptor), "S3")

    def schema(self) -> pa.Schema:
        return _read_parquet_schema(*_s3_bind(self._descriptor), "S3")

    def sample_table(self, sample_rows: int) -> pa.Table:
        return _read_parquet_sample(*_s3_bind(self._descriptor), "S3", sample_rows)

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return _read_parquet_sample_frame(*_s3_bind(self._descriptor), "S3", sample_rows)

    def to_frame(self) -> pd.DataFrame:
        return _read_parquet_frame(*_s3_bind(self._descriptor), "S3")


class S3CsvSource:
    """`ProfileSource` for an S3 CSV object.

    The row estimate and schema read one leading window. `sample_frame` reads ranged windows
    until it holds the rows asked for or the object ends, and refuses past 64 MiB. `to_frame`
    streams the object to pandas in pinned 1 MiB ranges."""

    def __init__(self, descriptor: dict[str, Any]) -> None:
        self._descriptor = descriptor
        _require_str(descriptor, "bucket", "s3")
        _require_str(descriptor, "key", "s3")

    def _size_and_window(self) -> tuple[int, bytes]:
        size, fetch = _s3_bind(self._descriptor)
        return size, _leading_window(size, fetch, "S3")

    def row_count(self) -> RowCount:
        size, window = self._size_and_window()
        return _csv_row_count_from_window(size, window)

    def schema(self) -> pa.Schema:
        size, window = self._size_and_window()
        # The sample parser trims a window cut mid-row to whole lines first.
        return _csv_schema_from_window(window, size, self._descriptor.get(LEXEME_KEY), "S3")

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        size, fetch = _s3_bind(self._descriptor)
        lexemes = self._descriptor.get(LEXEME_KEY)
        return _csv_rows_from_ranges(size, fetch, sample_rows, "S3", lexemes)

    def to_frame(self) -> pd.DataFrame:
        size, fetch = _s3_bind(self._descriptor)
        return _typed_csv_frame(size, fetch, "S3", self._descriptor.get(LEXEME_KEY))


def build_s3_profile_source(descriptor: dict[str, Any]) -> ProfileSource:
    fmt = descriptor.get("format")
    if fmt == "csv":
        return S3CsvSource(descriptor)
    if fmt == "parquet":
        return S3ParquetSource(descriptor)
    raise NotImplementedError(
        f"profile_source: unsupported s3 format {fmt!r}. V1 supports csv | parquet only."
    )


# ---------------------------------------------------------------------
# GCS
# ---------------------------------------------------------------------


def _gcs_blob(descriptor: dict[str, Any], client: Any) -> Any:
    bucket_name = _require_str(descriptor, "bucket", "gcs")
    object_name = _require_str(descriptor, "object", "gcs")
    return client.bucket(bucket_name).blob(object_name)


def _with_gcs_reads(descriptor: dict[str, Any], consume: Callable[[int, Fetch], Any]) -> Any:
    """Run `consume(size, fetch)` inside one GCS client block, every read on one generation.

    Q18: storage.Client owns an HTTP transport; the context manager closes it once every
    metadata and ranged read of this operation has completed.
    """
    with _clients.gcs_client() as client:
        blob = _gcs_blob(descriptor, client)
        size, generation = _clients.gcs_pinned_version(blob)

        def fetch(start: int, end_inclusive: int) -> bytes:
            return _clients.gcs_download(
                blob, start=start, end=end_inclusive, size=size, generation=generation
            )

        return consume(size, fetch)


class GcsParquetSource:
    """Bounded `ProfileSource` for a GCS Parquet object (footer + column chunk reads)."""

    def __init__(self, descriptor: dict[str, Any]) -> None:
        self._descriptor = descriptor

    def row_count(self) -> RowCount:
        return _with_gcs_reads(self._descriptor, lambda s, f: _read_parquet_row_count(s, f, "GCS"))

    def schema(self) -> pa.Schema:
        return _with_gcs_reads(self._descriptor, lambda s, f: _read_parquet_schema(s, f, "GCS"))

    def sample_table(self, sample_rows: int) -> pa.Table:
        return _with_gcs_reads(
            self._descriptor, lambda s, f: _read_parquet_sample(s, f, "GCS", sample_rows)
        )

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return _with_gcs_reads(
            self._descriptor, lambda s, f: _read_parquet_sample_frame(s, f, "GCS", sample_rows)
        )

    def to_frame(self) -> pd.DataFrame:
        return _with_gcs_reads(self._descriptor, lambda s, f: _read_parquet_frame(s, f, "GCS"))


class GcsCsvSource:
    """`ProfileSource` for a GCS CSV object.

    The row estimate and schema read one leading window. `sample_frame` reads ranged windows
    until it holds the rows asked for or the object ends, and refuses past 64 MiB. `to_frame`
    streams the object to pandas in pinned 1 MiB ranges."""

    def __init__(self, descriptor: dict[str, Any]) -> None:
        self._descriptor = descriptor

    def _size_and_window(self) -> tuple[int, bytes]:
        def window(size: int, fetch: Fetch) -> tuple[int, bytes]:
            return size, _leading_window(size, fetch, "GCS")

        result: tuple[int, bytes] = _with_gcs_reads(self._descriptor, window)
        return result

    def row_count(self) -> RowCount:
        size, window = self._size_and_window()
        return _csv_row_count_from_window(size, window)

    def schema(self) -> pa.Schema:
        size, window = self._size_and_window()
        # The sample parser trims a window cut mid-row to whole lines first.
        return _csv_schema_from_window(window, size, self._descriptor.get(LEXEME_KEY), "GCS")

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return _with_gcs_reads(
            self._descriptor,
            lambda size, fetch: _csv_rows_from_ranges(
                size, fetch, sample_rows, "GCS", self._descriptor.get(LEXEME_KEY)
            ),
        )

    def to_frame(self) -> pd.DataFrame:
        lexemes = self._descriptor.get(LEXEME_KEY)
        return _with_gcs_reads(
            self._descriptor, lambda s, f: _typed_csv_frame(s, f, "GCS", lexemes)
        )


def build_gcs_profile_source(descriptor: dict[str, Any]) -> ProfileSource:
    fmt = descriptor.get("format")
    if fmt == "csv":
        return GcsCsvSource(descriptor)
    if fmt == "parquet":
        return GcsParquetSource(descriptor)
    raise NotImplementedError(
        f"profile_source: unsupported gcs format {fmt!r}. V1 supports csv | parquet only."
    )


def _require_str(descriptor: dict[str, Any], field: str, kind: str) -> str:
    value = descriptor.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"profile_source: {kind} source missing {field}")
    return value


__all__ = [
    "GcsCsvSource",
    "GcsParquetSource",
    "S3CsvSource",
    "S3ParquetSource",
    "SampleWindowExceeded",
    "build_gcs_profile_source",
    "build_s3_profile_source",
]
