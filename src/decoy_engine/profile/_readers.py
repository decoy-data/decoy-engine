"""Bounded, metadata-first source readers for profiling.

Pattern: deferred materialization / metadata-first admission (Apache Spark
/ Dask, both Apache-2.0). See: Spark Catalyst logical-plan + action-on-
`.collect()`; Dask lazy graph + `.compute()`; both decide partitioning from
cheap source metadata and materialize only on an action. Parquet footer
metadata read via `pyarrow.parquet.read_metadata(...).num_rows` /
`ParquetFile.schema_arrow` (Apache Arrow, Apache-2.0) touches only the file
footer, not row-group column data; bounded samples come from
`ParquetFile.iter_batches`, Arrow's own row-group/batch streaming.

Why this module exists: `profile_source` used to hand every source to a flat
`pd.read_*`, materializing the whole frame only to then sample ~10k rows from
it. That eager materialization is what lets a large job OOM *inside profiling*,
before the runner-level bounded routing ever runs. The `ProfileSource` protocol
splits the three things profiling actually needs -- a true row count, a schema,
and a bounded sample -- so each can come from cheap metadata plus a
`<= sample_rows` read instead of a full-frame load.

Row-count honesty: Parquet gives an exact count in O(1) (footer `num_rows`);
fixed_width gives an exact count from one framing pass of its record parser
(O(bytes), no casts). CSV has no footer and newline-counting is O(bytes) I/O,
so its count is an explicit byte-size *estimate*
(`RowCount.exact=False`); downstream admission (SC7b) keys off that flag rather
than trusting a CSV number it cannot cheaply verify.

`LazySource` (previously in `execution/out_of_core/_source.py`) lives here now
as the single lazy-Parquet reader shared by profiling and the out-of-core
runner; the runner imports it through the re-export shim at its old path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import fileaccess
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._safe_text import SafeText
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess import FileAccess, FileHandle, FileRequest, FileRole
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.profile._fixed_width_reader import (
    count_fixed_width_records,
    read_fixed_width_handle,
)
from decoy_engine.profile._lazy_identity import check_batch_rows, hold_to_pin, unchanged_check
from decoy_engine.profile._policy_bound import _PolicyBound
from decoy_engine.profile._readers_csv import CsvFileSource, estimate_csv_rows
from decoy_engine.profile.arrow import head_table_from_batches, sample_table_frame
from decoy_engine.validation_result import CODES

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

# Fallback bounded sample size when a caller asks for a full scan
# (sample_rows=None) under residency="bounded" -- see profile_source. A full
# scan on a source too big to hold is exactly what this module removes, so the
# combination degrades to a bounded scan with a loud warning rather than OOM.
BOUNDED_FALLBACK_ROWS = 10_000


@dataclass(frozen=True)
class RowCount:
    """A table's total row count plus whether that count is exact.

    `exact=True` for Parquet (footer `num_rows`) and fixed_width (a framing
    pass); `exact=False` for CSV, whose count is an O(1) byte-size estimate.
    The flag rides onto `TableProfile.row_count_exact` so route admission knows
    whether it is trusting a footer count or an estimate.
    """

    value: int
    exact: bool


@runtime_checkable
class ProfileSource(Protocol):
    """One source, readable as cheap metadata plus a bounded sample.

    Separates the three things profiling needs so a large source is never
    fully materialized just to be sampled. `to_frame()` is the explicit
    opt-out (small-job / residency="full") full read.
    """

    def row_count(self) -> RowCount:
        """Total rows, exact or estimated, from cheap metadata only."""
        ...

    def schema(self) -> pa.Schema:
        """Arrow schema, from footer/header only (no full column scan)."""
        ...

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        """Exactly `sample_rows` rows when the source holds at least that many; fewer only
        when the read reached the end of the source. A caller may read a short frame as the
        end, so a reader never returns one for any other reason."""
        ...

    def to_frame(self) -> pd.DataFrame:
        """Full eager read. Opt-out for small jobs / whole-column scans."""
        ...


@dataclass(frozen=True)
class FooterFacts:
    """Everything routing needs about one Parquet file, read from one open handle's footer.

    `null_counts` is `(column, count)` per flat top-level column in schema order; a count is
    `None` when a row group has no null-count statistic, which is not "no nulls"."""

    num_rows: int
    schema: pa.Schema
    null_counts: tuple[tuple[str, int | None], ...]
    row_groups: int
    max_row_group_rows: int
    # Largest row group's `total_byte_size` (uncompressed), for the lifecycle estimate.
    max_row_group_bytes: int = 0


def _footer_null_counts(metadata: pq.FileMetaData) -> dict[str, int | None]:
    """Exact null count per flat top-level column from footer statistics, `None` when any
    non-empty row group lacks one. Nested columns have no single leaf and are omitted."""
    leaf_index = {metadata.schema.column(j).path: j for j in range(metadata.num_columns)}
    counts: dict[str, int | None] = {}
    for name in metadata.schema.to_arrow_schema().names:
        leaf = leaf_index.get(name)
        if leaf is None:
            continue
        total = 0
        complete = True
        for group in range(metadata.num_row_groups):
            if metadata.row_group(group).num_rows == 0:
                continue
            stats = metadata.row_group(group).column(leaf).statistics
            if stats is None or not stats.has_null_count:
                complete = False
                break
            total += stats.null_count
        counts[name] = total if complete else None
    return counts


def footer_facts_of(parquet_file: pq.ParquetFile) -> FooterFacts:
    """The routing facts of an open file, from its own footer (no second open, no data read)."""
    metadata = parquet_file.metadata
    groups = [metadata.row_group(i).num_rows for i in range(metadata.num_row_groups)]
    return FooterFacts(
        num_rows=metadata.num_rows,
        schema=parquet_file.schema_arrow,
        null_counts=tuple(_footer_null_counts(metadata).items()),
        row_groups=len(groups),
        max_row_group_rows=max(groups, default=0),
        max_row_group_bytes=max(
            (metadata.row_group(i).total_byte_size for i in range(metadata.num_row_groups)),
            default=0,
        ),
    )


class OpenedLazyBatches:
    """One open Parquet handle: its footer facts, a batch iterator and the owner of the close.

    `schema`, the facts and `batches` all come from the same handle, so what a caller
    validates is what it reads. `close()` is idempotent and safe to call from a `finally`
    on any exit, including one before the first batch."""

    def __init__(
        self,
        parquet_file: pq.ParquetFile,
        batch_rows: int,
        use_threads: bool,
        handle: FileHandle | None = None,
        columns: Sequence[str] | None = None,
        at_end: Callable[[], object] = lambda: None,
    ) -> None:
        self._parquet_file = parquet_file
        # The authorized handle lives as long as the batches do, through early failure and
        # interrupted consumption, because a strict handle's descriptor is the file.
        self._handle = handle
        self._closed = False
        self._at_end = at_end
        self.facts = footer_facts_of(parquet_file)
        # The projection narrows the batches only; `facts` stay the whole file's.
        self.batches = self._read(batch_rows, use_threads, columns)

    @property
    def schema(self) -> pa.Schema:
        return self.facts.schema

    @property
    def num_rows(self) -> int:
        return self.facts.num_rows

    @property
    def row_groups(self) -> int:
        return self.facts.row_groups

    @property
    def max_row_group_rows(self) -> int:
        return self.facts.max_row_group_rows

    def _read(
        self, batch_rows: int, use_threads: bool, columns: Sequence[str] | None
    ) -> Iterator[pa.RecordBatch]:
        # Wrap pyarrow's own iterator in a Python generator, as `iter_batches` does.
        # Returning the C-level iterator raw makes a downstream `yield from` raise
        # `RuntimeError: generator raised StopIteration` on Python 3.10 for an empty file:
        # the iterator's StopIteration escapes the consuming generator frame (PEP 479).
        projection = {} if columns is None else {"columns": list(columns)}
        if self._handle is not None:
            yield from arrow_adapter.iter_batches(
                self._handle,
                self._parquet_file,
                batch_size=batch_rows,
                use_threads=use_threads,
                **projection,
            )
        else:
            yield from self._parquet_file.iter_batches(
                batch_size=batch_rows, use_threads=use_threads, **projection
            )
        self._at_end()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._parquet_file.close()
            finally:
                if self._handle is not None:
                    self._handle.close()


@dataclass(frozen=True)
class LazySource:
    """A batch-readable handle onto one on-disk Parquet file.

    Holds only a path and the policy it was built under: every read (batches, schema, row
    count) asks that policy for the file fresh, so passing a `LazySource` around never pins
    a resident Arrow table and a later read is judged by the policy that created the source
    even after the entry point returned. Reading is delegated to
    `pyarrow.parquet.ParquetFile.iter_batches`, which decodes one `batch_size` chunk at a
    time; schema and row count come from the footer, which holds no column data.
    One `LazySource` reads one file: the first facts read (or `unchanged_check`) pins it, and
    every later read of another file, or of one changed since, is refused. Make a new one after
    the file was rewritten. `pins=False` is for a source made for one read.
    """

    path: Path
    access: FileAccess | None = field(default=None, compare=False, repr=False)
    field_key: str = field(default="source.path", compare=False)
    pins: bool = field(default=True, compare=False, repr=False, kw_only=True)
    _pin: dict[str, Any] = field(default_factory=dict, init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.access is None:
            object.__setattr__(self, "access", fileaccess.capture())

    def _handle(self) -> FileHandle:
        if self.access is None:  # pragma: no cover - set in __post_init__
            raise fileaccess.FileAccessUnavailable(SafeText.const("no file access policy"))
        return self.access.open_read(
            FileRequest(FileRole.SOURCE, "read", str(self.path), self.field_key)
        )

    def _pinned(self, pin: dict[str, Any] | None = None) -> FileHandle:
        return self._held(self._pin if pin is None else pin, self._handle())

    def _held(self, pin: dict[str, Any], handle: FileHandle) -> FileHandle:
        return hold_to_pin(pin, self.field_key, handle) if self.pins else handle

    def unchanged_check(self, table: str, detail: str) -> Callable[[], None]:
        """Pin now and return the check, for a caller that reads through this source twice."""
        return unchanged_check(table, self._pinned, detail)

    def _profile_reader(self) -> ProfileSource:
        return ParquetFileSource(self.path, self.access, self.field_key, lazy=self)

    def iter_batches(
        self, batch_rows: int, *, columns: list[str] | None = None
    ) -> Iterator[pa.RecordBatch]:
        """Yield the file's rows as batches of at most `batch_rows` each."""
        return self._iter_batches(check_batch_rows(batch_rows), columns)

    def _iter_batches(self, batch_rows: int, columns: list[str] | None) -> Iterator[pa.RecordBatch]:
        read = dict(self._pin)
        handle = self._pinned(read)
        try:
            parquet_file = arrow_adapter.parquet_file(handle)
            yield from arrow_adapter.iter_batches(
                handle,
                parquet_file,
                batch_size=batch_rows,
                **({} if columns is None else {"columns": columns}),
            )
            self._held(read, handle)
        finally:
            handle.close()

    def open_batches(
        self,
        batch_rows: int,
        *,
        pre_buffer: bool | None = None,
        buffer_size: int = 0,
        use_threads: bool = True,
        columns: Sequence[str] | None = None,
    ) -> OpenedLazyBatches:
        """Open the file once and return its footer facts, a batch iterator and the owner
        of the close, so the schema a caller validates is the schema its batches are read
        under. `schema` then `iter_batches` reopens the file twice and leaves a gap in
        which it can change; a caller that must trust the two agree needs this. The schema
        is real even for a zero-row file, whose iterator yields none.

        `pre_buffer=None` omits the argument, so each installed PyArrow keeps its own
        default (`False` on 24.0.0, `True` on 25.0.1); pass it to pin the behavior.
        `buffer_size` and `use_threads` default to pyarrow's own defaults. `columns` narrows the
        batches; the schema and facts stay the whole file's."""
        batch_rows = check_batch_rows(batch_rows)
        options: dict[str, Any] = {}
        if pre_buffer is not None:
            options["pre_buffer"] = pre_buffer
        if buffer_size:
            options["buffer_size"] = buffer_size
        read = dict(self._pin)
        handle = self._handle()
        try:
            parquet_file = arrow_adapter.parquet_file(handle, **options)
        except BaseException:
            handle.close()
            raise
        try:
            held = partial(self._held, read, handle)
            return OpenedLazyBatches(parquet_file, batch_rows, use_threads, held(), columns, held)
        except BaseException:
            parquet_file.close()
            handle.close()
            raise

    def footer_facts(self) -> FooterFacts:
        """Schema, row count, footer null counts and row-group layout from ONE open handle.

        The `schema`, `num_rows` and `column_null_counts` accessors each reopen the file; a
        caller that needs the facts to agree with one another reads them here."""
        with self._pinned() as handle, arrow_adapter.parquet_file(handle) as parquet_file:
            return footer_facts_of(parquet_file)

    @property
    def schema(self) -> pa.Schema:
        """The file's Arrow schema, read from the Parquet footer only."""
        # The ParquetFile is closed here too, not left to garbage collection: entry checks
        # read this before any batch.
        with self._pinned() as handle, arrow_adapter.parquet_file(handle) as parquet_file:
            return parquet_file.schema_arrow

    @property
    def num_rows(self) -> int:
        """The file's total row count, read from the Parquet footer only."""
        with self._pinned() as handle:
            return int(arrow_adapter.read_metadata(handle).num_rows)

    def column_null_counts(self) -> dict[str, int | None]:
        """Exact null count per flat top-level column, from footer statistics only.

        `None` when any row group lacks a null count for the column (statistics
        written off), so the caller must not read it as "no nulls". A file with no
        rows (no row groups, or only empty ones) has none. Nested columns have no single leaf and are omitted.
        """
        with self._pinned() as handle:
            return _footer_null_counts(arrow_adapter.read_metadata(handle))

    def to_table(self, columns: list[str] | None = None) -> pa.Table:
        """Read the file (or just `columns`) into memory. Fallback for small jobs only.

        A file that repeats any top-level field name is refused inside the guarded read, whichever
        columns are requested, with a fixed text: pyarrow's own text differs between versions.
        Every other failure is what `pq.read_table` raises."""
        with self._pinned(dict(self._pin)) as handle:
            return arrow_adapter.read_unique_table(handle, columns)


@dataclass(frozen=True)
class ParquetFileSource(_PolicyBound):
    """`ProfileSource` for a local Parquet file, backed by `LazySource`.

    row_count/schema come from the footer; the bounded sample is the first
    `sample_rows` rows via `iter_batches`. `pd.read_parquet` is never called
    on the whole file on the bounded path (only `to_frame()` reads everything).
    """

    path: Path
    access: FileAccess | None = field(default=None, compare=False, repr=False)
    field_key: str = field(default="source.path", compare=False)
    lazy: LazySource | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.access is None:
            object.__setattr__(self, "access", fileaccess.capture())

    @classmethod
    def from_lazy(cls, lazy: LazySource) -> ProfileSource:
        """A supplied source's own reader: its format, policy and pin."""
        return lazy._profile_reader()

    def _lazy(self) -> LazySource:
        return self.lazy or LazySource(self.path, self.access, self.field_key, pins=False)

    def unchanged_check(self, table: str, detail: str) -> Callable[[], None]:
        return (self.lazy.unchanged_check if self.lazy else super().unchanged_check)(table, detail)

    def row_count(self) -> RowCount:
        return RowCount(self._lazy().num_rows, exact=True)

    def schema(self) -> pa.Schema:
        return self._lazy().schema

    def sample_table(self, sample_rows: int) -> pa.Table:
        return head_table_from_batches(
            self._lazy().iter_batches(sample_rows), sample_rows, self._lazy().schema
        )

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        return sample_table_frame(self.sample_table(sample_rows))

    def to_frame(self) -> pd.DataFrame:
        return arrow_to_frame(
            self._lazy().to_table(),
            on_unrepresentable=source_column_unrepresentable(),
            widen=True,
        )


@dataclass(frozen=True)
class FixedWidthFileSource(_PolicyBound):
    """`ProfileSource` for a local fixed-width file.

    Row count is exact and costs one framing pass of the shared record parser (no casts; blank
    lines skipped, a missing final newline fine). The bounded sample reads only
    the first `sample_rows` records.
    """

    path: Path
    layout: Any
    access: FileAccess | None = field(default=None, compare=False, repr=False)
    field_key: str = field(default="source.path", compare=False)

    def __post_init__(self) -> None:
        if self.access is None:
            object.__setattr__(self, "access", fileaccess.capture())

    def row_count(self) -> RowCount:
        with self._handle() as handle:
            return RowCount(count_fixed_width_records(handle, self.layout), exact=True)

    def schema(self) -> pa.Schema:
        with self._handle() as handle:
            one_row = read_fixed_width_handle(handle, self.layout, max_records=1)
        return pa.Table.from_pandas(one_row, preserve_index=False).schema

    def sample_frame(self, sample_rows: int) -> pd.DataFrame:
        with self._handle() as handle:
            return read_fixed_width_handle(handle, self.layout, max_records=sample_rows)

    def to_frame(self) -> pd.DataFrame:
        with self._handle() as handle:
            return read_fixed_width_handle(handle, self.layout)


# ---------------------------------------------------------------------
# Shared helpers (reused by the cloud readers)
# ---------------------------------------------------------------------


# What a proof read may raise because of its data, not because of access or IO: a row
# that does not parse, or bytes that do not decode. Such a failure still shows that a row
# exists, so it is an answer to the proof question, never a profile failure.
PROOF_READ_ERRORS: tuple[type[Exception], ...] = (pd.errors.ParserError, UnicodeDecodeError)


def is_row_error(exc: Exception) -> bool:
    """`PROOF_READ_ERRORS`, or the refusal of a CSV record with more fields than the header."""
    if isinstance(exc, PipelineValidationError):
        return exc.code == CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH
    return isinstance(exc, PROOF_READ_ERRORS)


def has_row_beyond(read_sample: Callable[[int], pd.DataFrame], n: int) -> bool:
    """Whether the source holds a row after the first `n`.

    The one end-of-source proof read. It answers that question only: its frame is counted
    and dropped, so it never changes the profiled sample, and a data error in it (a row
    past `n` that does not parse) means the row exists. Access and IO errors are not
    caught; the `n`-row read that builds the sample runs before this and keeps its own."""
    try:
        return len(read_sample(n + 1)) > n
    except Exception as exc:
        if not is_row_error(exc):
            raise
        return True


# ---------------------------------------------------------------------
# Factory: descriptor -> ProfileSource
# ---------------------------------------------------------------------


@fileaccess.entry_point
def build_declared_source(
    table: str, descriptor: dict[str, Any], *, file_access: FileAccess | None = None
) -> ProfileSource:
    """The `ProfileSource` for config table `table`, read under its own config position
    `sources.<table>.path`. Every reader of a declared source goes through here, so a policy
    that grants access per position sees the same key from each of them."""
    return build_profile_source(
        descriptor, field_key=f"sources.{table}.path", table=table, file_access=file_access
    )


@fileaccess.entry_point
def build_profile_source(
    descriptor: dict[str, Any],
    *,
    field_key: str = "source.path",
    table: str = "source",
    file_access: FileAccess | None = None,
) -> ProfileSource:
    """Build the `ProfileSource` for one validated source descriptor. A local file is
    read through the installed policy under `field_key`, the config position it came from.

    Dispatches on `type` (file/s3/gcs) exactly as the old eager loader did.
    Cloud readers are imported lazily so the boto3 / google-cloud SDKs stay
    optional dependencies loaded only when a cloud source is actually used.
    """
    src_type = descriptor.get("type")
    if src_type == "file":
        return _build_file_source(descriptor, field_key, table=table)
    if src_type == "s3":
        from decoy_engine.profile._cloud_readers import build_s3_profile_source

        return build_s3_profile_source(descriptor, table)
    if src_type == "gcs":
        from decoy_engine.profile._cloud_readers import build_gcs_profile_source

        return build_gcs_profile_source(descriptor, table)
    raise NotImplementedError(
        f"profile_source: unsupported source type "
        f"{fileaccess.shown(repr(src_type), _at(field_key, 'type'))}. "
        "Supported types: file, s3, gcs (S18 adds sftp; V2.1 adds db)."
    )


def _at(field_key: str, name: str) -> str:
    """Where a refused descriptor field sits. A strict refusal names this, never the value,
    which may be a path (a `Path`, a layout file, a mistyped format)."""
    base = field_key[: -len(".path")] if field_key.endswith(".path") else field_key
    return f"the value at {base}.{name}"


def _build_file_source(
    descriptor: dict[str, Any], field_key: str, *, table: str = "source"
) -> ProfileSource:
    from decoy_engine.profile._lazy_build import descriptor_path, file_format

    descriptor_path(descriptor, field_key)
    fmt = descriptor.get("format")
    entry = file_format(fmt)
    if entry is None:
        raise NotImplementedError(
            f"profile_source: unsupported file format {fileaccess.shown(repr(fmt), _at(field_key, 'format'))}. "
            "V1 supports csv | parquet | fixed_width only."
        )
    return entry.resident(descriptor, field_key, table)


__all__ = [
    "BOUNDED_FALLBACK_ROWS",
    "PROOF_READ_ERRORS",
    "CsvFileSource",
    "FixedWidthFileSource",
    "FooterFacts",
    "LazySource",
    "OpenedLazyBatches",
    "ParquetFileSource",
    "ProfileSource",
    "RowCount",
    "build_profile_source",
    "estimate_csv_rows",
    "footer_facts_of",
    "has_row_beyond",
    "is_row_error",
]
