"""Bounded S3 / GCS `ProfileSource` readers.

Pattern: HTTP ranged reads + Parquet footer metadata (Apache Arrow / AWS S3
GetObject Range / GCS objects.get Range; all vendor-standard). Every read is a
byte range pinned to the version seen with the size (S3 `IfMatch` on the HEAD
ETag, GCS `ifGenerationMatch`), so a Parquet footer + one Arrow batch, a CSV's
first `<= sample_rows` rows, or a whole frame streamed in pieces never asks for
the whole object in one response and never mixes two versions of it.

Companion to `profile/_readers.py`. The engine never sees raw secrets:
`credentials_ref` is opaque and the SDKs walk their default credential chain.
Error bodies are wrapped so the raw SDK exception string (which can carry
endpoint URLs / request metadata) never reaches job logs.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from functools import partial
from typing import Any, BinaryIO, cast

import pandas as pd
import pyarrow as pa

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._lexeme import declared_of, pandas_lexeme_kwargs
from decoy_engine.connectors import _clients
from decoy_engine.contracts.read_as_text import read_as_text_columns
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.fileaccess.adapters import pandas as pandas_adapter
from decoy_engine.fileaccess.adapters.memory import StreamHandle
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.io import open_text_parquet
from decoy_engine.io.csv_bytes import ByteVet, GuardedBytes
from decoy_engine.io.number_text import LongExponentWatch
from decoy_engine.profile._cloud_ranges import (
    _RANGE_PIECE_BYTES,
    Fetch,
    _fetch_span,
    _line_ends,
    _RangeFileReader,
)
from decoy_engine.profile._csv_decode import named_read, names_its_table, stream_fault
from decoy_engine.profile._csv_guard import passes_through
from decoy_engine.profile._csv_numbers import text_columns, typed_frame
from decoy_engine.profile._csv_reader import byte_refusals, header_widths, source_refusal
from decoy_engine.profile._readers import ProfileSource, RowCount, is_row_error
from decoy_engine.profile._readers_csv import _csv_row_count_from_window, past_blank_lead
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
_CSV_STREAM_PIECE_BYTES = 1 << 20  # CSV `to_frame` streams the object in pieces this size
_Text = tuple[tuple[str, ...], str]  # a source's `read_as_text` columns and its table name


class SampleWindowExceeded(PermanentError):  # noqa: N818 - coded condition
    """The sample rows were not within `_CSV_SAMPLE_MAX_BYTES` of a larger object."""

    code = _connector_reasons.SAMPLE_WINDOW_EXCEEDED

    def __init__(self) -> None:
        super().__init__(
            "The CSV sample rows were not found within the 64 MiB sample read limit; "
            "profile a local copy of the object instead.",
            kind="rejected",
        )


def _parquet(size: int, fetch: Fetch, provider: str, text: _Text) -> tuple[StreamHandle, Any]:
    """The open object, with the source's `read_as_text` columns as text."""
    stream = pa.PythonFile(
        _RangeFileReader(size, fetch, provider, piece=_RANGE_PIECE_BYTES), mode="r"
    )
    handle = StreamHandle(stream, provider)
    # pre_buffer=False: one request per column chunk, never a coalesced row-group read.
    return handle, open_text_parquet(handle, *text, pre_buffer=False)


def _read_parquet_row_count(size: int, fetch: Fetch, provider: str) -> RowCount:
    return RowCount(_parquet(size, fetch, provider, ((), ""))[1].metadata.num_rows, exact=True)


def _read_parquet_schema(size: int, fetch: Fetch, provider: str, text: _Text) -> pa.Schema:
    return _parquet(size, fetch, provider, text)[1].schema_arrow


def _read_parquet_sample(
    size: int, fetch: Fetch, provider: str, text: _Text, rows: int, convert: Any = None
) -> Any:
    """The bounded sample as an Arrow table, or what `convert` makes of it. `convert` runs inside
    the strict read guard, so a cell's text from a failed conversion is scrubbed and the coded
    refusal for a column pandas cannot hold passes unchanged."""
    handle, pf = _parquet(size, fetch, provider, text)

    def collect(batches: Any) -> Any:
        table = head_table_from_batches(batches, rows, pf.schema_arrow)
        return table if convert is None else convert(table)

    return arrow_adapter.collect_batches(handle, pf, collect, batch_size=rows)


def _read_parquet_frame(size: int, fetch: Fetch, provider: str, text: _Text) -> pd.DataFrame:
    """The object as `pd.read_parquet` gives it, one column chunk per request. The schema keeps
    the pandas metadata (index, categoricals, timezones) and a file with no row groups valid."""
    handle, pf = _parquet(size, fetch, provider, text)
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


def _typed_csv_frame(
    size: int, fetch: Fetch, provider: str, lexemes: Any, table: str | None = None
) -> Any:
    read = partial(_read_csv_frame, size, fetch, provider, lexemes, table)
    return typed_frame(read, LongExponentWatch(), lexemes or (), text_rows=None)


def _read_csv_frame(
    size: int,
    fetch: Fetch,
    provider: str,
    lexemes: Any,
    table: str | None = None,
    watch: Any = None,
    **options: Any,
) -> pd.DataFrame:
    raw = _RangeFileReader(size, fetch, provider, piece=_CSV_STREAM_PIECE_BYTES)
    guarded = GuardedBytes(
        lambda: io.BufferedReader(raw, _CSV_STREAM_PIECE_BYTES),
        *byte_refusals(provider),
        watch and watch.note,
        header_widths(table or provider, ",", None),
    )
    options = {**pandas_lexeme_kwargs(lexemes), **options}
    named = stream_fault(source_refusal, table or provider, guarded.check)
    passes = passes_through(headed=True, typed_fault_of=named, unnamed_decoder=False)
    with StreamHandle(cast("BinaryIO", guarded), provider) as handle:  # the coded refusals cross it
        return named_read(
            lambda: pandas_adapter.read_csv(handle, decoder_passthrough=passes, **options), named
        )


def _leading_window(size: int, fetch: Fetch, provider: str) -> bytes:
    """The leading bytes of a CSV object for the row estimate and the schema, vetted.

    Every fetched byte goes through the byte guard before it is trimmed, counted or parsed.
    A window that is a prefix of a larger object is extended while it holds no line end (a
    header cut mid-name must not read as the header), within the sample byte limit. Blank lines
    before the header do not use up the window: it then reaches one window past them. A trailing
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
        if b"\n" in buffer.removeprefix(b"\xef\xbb\xbf").lstrip():  # past blank lines
            limit = min(size, _CSV_SAMPLE_MAX_BYTES)
            window, sample = past_blank_lead(buffer, _CSV_SAMPLE_WINDOW_BYTES, limit)
            if window:
                continue
            if sample.endswith(b"\r") and len(sample) == len(
                buffer
            ):  # else the next byte was vetted
                # One byte decides the CR. It is vetted only: the window stays as it was, so a
                # CRLF on the boundary changes neither the rows read nor the budget.
                vet.feed(_fetch_span(fetch, len(buffer), len(buffer), provider))
            return sample
        if len(buffer) >= _CSV_SAMPLE_MAX_BYTES:
            raise SampleWindowExceeded()
        window *= 2


def _csv_sample_from_window(
    window: bytes, size: int, sample_rows: int, lexeme_columns: Any = None, table: str = "source"
) -> pd.DataFrame:
    """Parse up to `sample_rows` rows from a leading CSV byte window.

    A prefix of a larger object may end mid-row; that fragment is dropped. Mixed columns are settled
    by `_csv_schema_from_window`. A failure the read can name leaves as its refusal.
    """
    whole = len(window) >= size
    if not whole:
        # One copy up to the last newline; both callers hand over a prefix that holds one.
        window = window[: window.rfind(b"\n") + 1]
    widths = header_widths(table, ",", sample_rows)
    window = widths.feed(window)
    if whole:
        window += widths.end()
    frame, typed = pd.DataFrame(), pandas_lexeme_kwargs(lexeme_columns)
    try:
        for options in [{"dtype": str}, typed] if LongExponentWatch().note(window) else [typed]:
            frame = pd.read_csv(io.BytesIO(window), nrows=sample_rows, index_col=False, **options)
            if options is not typed:
                typed["dtype"] = text_columns([frame], lexeme_columns or ())
        return frame
    except Exception as exc:
        refusal = stream_fault(source_refusal, table, widths, whole=whole)(exc)
        if refusal is None:
            raise
    raise refusal


def _csv_schema_from_window(
    window: bytes, size: int, lexeme_columns: Any, provider: str, table: str | None = None
) -> pa.Schema:
    """The Arrow schema of a CSV's leading window.

    An object column whose non-null values are not all text (numbers and text from different
    parser chunks) is text, except a column of only booleans, which stays boolean. The conversion
    is guarded: Arrow's error text names the cell it could not convert."""
    head = _csv_sample_from_window(
        window, size, _CSV_ESTIMATE_ROWS, lexeme_columns, table or provider
    )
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


def _csv_rows_from_ranges(
    size: int,
    fetch: Fetch,
    n: int,
    provider: str,
    lexeme_columns: Any = None,
    table: str | None = None,
) -> pd.DataFrame:
    """The first `n` data rows of a CSV object, fewer only when the object has fewer. Fetches the first
    window, then ranged windows of doubling size appended to the buffer (a byte is never fetched
    twice), until the buffer cut at its last newline parses to `n + 1` rows or the buffer is the
    whole object. One row past `n` proves row `n` complete. A prefix that ends `n` lines or fewer
    cannot hold `n + 1` rows and is not parsed, so a sample that needs the whole object costs one
    parse, not one per window. A row error on a prefix may be a quoted field cut open at the last
    newline, so it fetches again; on the whole object it is raised as `to_frame` would. A record
    with too many fields is no such cut, so that refusal decides at once. A ranged response shorter
    than asked raises `source_changed`: the object shrank or the store misbehaved. The bytes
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
            frame, last = None, whole
            try:
                frame = _csv_sample_from_window(
                    buffer, size, n + 1, lexeme_columns, table or provider
                )
            except Exception as exc:
                prefix_of_blanks = isinstance(exc, pd.errors.EmptyDataError) and not whole
                if not prefix_of_blanks and not is_row_error(exc):
                    raise
                last = whole or isinstance(exc, PipelineValidationError)
            if frame is None:
                if last:
                    # Row `n + 1` is on the object and does not parse: a row exists past `n`,
                    # which is all the proof asks. The `n` rows themselves must still parse,
                    # and an error there is raised as `to_frame` would. Read outside the
                    # `except` block so the first error is not left as the second's context.
                    return _csv_sample_from_window(
                        buffer, size, n, lexeme_columns, table or provider
                    )
            elif len(frame) <= n:
                if whole:
                    return frame
            else:
                # Row `n + 1` only proved row `n` complete; the sample is parsed again from
                # `n` rows so that row cannot change a column's inferred type.
                frame = None
                return _csv_sample_from_window(buffer, size, n, lexeme_columns, table or provider)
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

    def __init__(self, descriptor: dict[str, Any], table: str | None = None) -> None:
        self._descriptor = descriptor
        self._text = (read_as_text_columns(descriptor), table or "source")
        _require_str(descriptor, "bucket", "s3")
        _require_str(descriptor, "key", "s3")

    def row_count(self) -> RowCount:
        return _read_parquet_row_count(*_s3_bind(self._descriptor), "S3")

    def schema(self) -> pa.Schema:
        return _read_parquet_schema(*_s3_bind(self._descriptor), "S3", self._text)

    def sample_table(self, sample_rows: int) -> pa.Table:
        return _read_parquet_sample(*_s3_bind(self._descriptor), "S3", self._text, sample_rows)

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        bound = _s3_bind(self._descriptor)
        return _read_parquet_sample(*bound, "S3", self._text, sample_rows, sample_table_frame)

    def to_frame(self) -> pd.DataFrame:
        return _read_parquet_frame(*_s3_bind(self._descriptor), "S3", self._text)


@names_its_table
class S3CsvSource:
    """`ProfileSource` for an S3 CSV object. The row estimate and schema read one leading window.
    `sample_frame` reads ranged windows until it holds the rows asked for or the object ends, and
    refuses past 64 MiB. `to_frame` streams the object to pandas in pinned 1 MiB ranges."""

    def __init__(self, descriptor: dict[str, Any], table: str | None = None) -> None:
        self._descriptor = descriptor
        self._table = table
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
        return _csv_schema_from_window(
            window, size, declared_of(self._descriptor), "S3", self._table
        )

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        size, fetch = _s3_bind(self._descriptor)
        lexemes = declared_of(self._descriptor)
        return _csv_rows_from_ranges(size, fetch, sample_rows, "S3", lexemes, self._table)

    def to_frame(self) -> pd.DataFrame:
        size, fetch = _s3_bind(self._descriptor)
        return _typed_csv_frame(size, fetch, "S3", declared_of(self._descriptor), self._table)


def build_s3_profile_source(descriptor: dict[str, Any], table: str | None = None) -> ProfileSource:
    fmt = descriptor.get("format")
    if fmt == "csv":
        return S3CsvSource(descriptor, table)
    if fmt == "parquet":
        return S3ParquetSource(descriptor, table)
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

    def __init__(self, descriptor: dict[str, Any], table: str | None = None) -> None:
        self._descriptor = descriptor
        self._text = (read_as_text_columns(descriptor), table or "source")

    def _read(self, read: Callable[..., Any], *more: Any) -> Any:
        return _with_gcs_reads(self._descriptor, lambda s, f: read(s, f, "GCS", *more))

    def row_count(self) -> RowCount:
        return self._read(_read_parquet_row_count)

    def schema(self) -> pa.Schema:
        return self._read(_read_parquet_schema, self._text)

    def sample_table(self, sample_rows: int) -> pa.Table:
        return self._read(_read_parquet_sample, self._text, sample_rows)

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return self._read(_read_parquet_sample, self._text, sample_rows, sample_table_frame)

    def to_frame(self) -> pd.DataFrame:
        return self._read(_read_parquet_frame, self._text)


@names_its_table
class GcsCsvSource:
    """`ProfileSource` for a GCS CSV object, read as `S3CsvSource` reads one."""

    def __init__(self, descriptor: dict[str, Any], table: str | None = None) -> None:
        self._descriptor = descriptor
        self._table = table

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
        return _csv_schema_from_window(
            window, size, declared_of(self._descriptor), "GCS", self._table
        )

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return _with_gcs_reads(
            self._descriptor,
            lambda size, fetch: _csv_rows_from_ranges(
                size, fetch, sample_rows, "GCS", declared_of(self._descriptor), self._table
            ),
        )

    def to_frame(self) -> pd.DataFrame:
        lexemes = declared_of(self._descriptor)
        return _with_gcs_reads(
            self._descriptor, lambda s, f: _typed_csv_frame(s, f, "GCS", lexemes, self._table)
        )


def build_gcs_profile_source(descriptor: dict[str, Any], table: str | None = None) -> ProfileSource:
    fmt = descriptor.get("format")
    if fmt == "csv":
        return GcsCsvSource(descriptor, table)
    if fmt == "parquet":
        return GcsParquetSource(descriptor, table)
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
