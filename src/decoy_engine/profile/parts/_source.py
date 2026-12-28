"""`PartsLazySource`: the parts of one set read one after the other, behind `LazySource`.

Routing, the planner and the chunked input test `isinstance(src, LazySource)`, so a subclass
needs no branch of its own, as `CsvLazySource` and `FixedWidthLazySource` show. Pattern: a
Spark file index and a `pyarrow.dataset` fragment scan read a fixed, ordered list of files.
No library is ever handed the folder, so no folder name becomes a column.

The reader takes the list and a function that opens a name from its `PartsFolder`; it does not
know how the list was made. Every footer is read and compared before the first row. One part is
open at a time, and batches are cut again across parts, so a part edge is never a batch edge.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NoReturn, Protocol, TypeVar

import pyarrow as pa

from decoy_engine._execution_error import name_repr
from decoy_engine._safe_text import is_memory_failure, passes_by_type
from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.io.source_refusals import source_refusal
from decoy_engine.profile._lazy_identity import (
    LazyFileIdentity,
    PartPin,
    SetPin,
    check_batch_rows,
)
from decoy_engine.profile._readers import (
    FooterFacts,
    LazySource,
    OpenedLazyBatches,
    footer_facts_of,
)
from decoy_engine.profile.parts._agree import agree
from decoy_engine.reasons import config as codes

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator, Sequence

    from decoy_engine.fileaccess import DirHandle, FileAccess, FileHandle

_T = TypeVar("_T")


class PartsFolder(Protocol):
    """Where the parts of a set come from."""

    def list_parts(self, access: FileAccess) -> tuple[PartPin, ...]:
        """The parts as they are now, in part order; at least one."""
        ...

    def open_dir(self, access: FileAccess) -> DirHandle:
        """A handle that opens each listed part by name."""
        ...


def _footer(directory: DirHandle, name: str) -> FooterFacts:
    with (
        directory.open_file(name) as handle,
        arrow_adapter.parquet_file(handle) as parquet_file,
    ):
        return footer_facts_of(parquet_file)


def _retag(batch: pa.RecordBatch, schema: pa.Schema) -> pa.RecordBatch:
    """`batch` under the set's schema; only metadata differs between parts that agreed."""
    if batch.schema.equals(schema, check_metadata=True):
        return batch
    if not batch.num_columns:
        return batch.replace_schema_metadata(schema.metadata)
    return pa.RecordBatch.from_arrays(batch.columns, schema=schema)


def _retag_table(table: pa.Table, schema: pa.Schema) -> pa.Table:
    if not table.num_columns:
        return table  # only its row count is used, and replacing metadata would lose it
    return pa.Table.from_arrays(table.columns, schema=schema)


def _no_columns(rows: int, schema: pa.Schema) -> pa.RecordBatch:
    """A batch of `rows` rows and no column; Arrow keeps no count when it concatenates them."""
    filler = pa.RecordBatch.from_arrays([pa.nulls(rows)], names=["filler"]).select([])
    return filler.replace_schema_metadata(schema.metadata)


def _join(held: list[pa.RecordBatch]) -> pa.RecordBatch:
    if len(held) == 1:
        return held[0]
    if not held[0].num_columns:
        return _no_columns(sum(batch.num_rows for batch in held), held[0].schema)
    return pa.Table.from_batches(held).combine_chunks().to_batches()[0]


def _recut(
    batches: Iterator[pa.RecordBatch], batch_rows: int
) -> Generator[pa.RecordBatch, None, None]:
    """The same rows as batches of exactly `batch_rows`, the last one shorter."""
    held: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        while batch.num_rows:
            head = batch.slice(0, batch_rows - rows)
            batch = batch.slice(head.num_rows)
            held.append(head)
            rows += head.num_rows
            if rows == batch_rows:
                yield _join(held)
                held, rows = [], 0
    if held:
        yield _join(held)


class OpenedPartsBatches(OpenedLazyBatches):
    """The set counterpart of `OpenedLazyBatches`: the same attributes over every part."""

    # Does not call the Parquet constructor: there is no one ParquetFile to hand it.
    def __init__(self, facts: FooterFacts, batches: Generator[pa.RecordBatch, None, None]) -> None:
        self._closed = False
        self._stream = batches
        self.facts = facts
        self.batches = batches

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._stream.close()


@dataclass(frozen=True)
class PartsLazySource(SetPin, LazyFileIdentity, LazySource):
    """A batch-readable handle onto the parts of one folder. `path` is the folder.

    The set of files is pinned at the first read of facts. Every later facts read, and the end
    of every stream and `to_table`, lists the folder again and refuses a change."""

    pattern: str = field(kw_only=True)
    folder: PartsFolder = field(kw_only=True, compare=False, repr=False)
    table: str = field(default="source", compare=False, kw_only=True)
    _seen: dict[str, Any] = field(default_factory=dict, compare=False, repr=False, kw_only=True)

    def _policy(self) -> FileAccess:
        if self.access is None:  # pragma: no cover - set in LazySource.__post_init__
            raise AssertionError("no file access policy")
        return self.access

    def _handle(self) -> NoReturn:
        raise NotImplementedError("a parts source has no single file")

    def _list_parts(self) -> tuple[PartPin, ...]:
        return self.folder.list_parts(self._policy())

    def _guarded(self, position: int, total: int, step: Callable[[], _T]) -> _T:
        """`step()` on one part. A changed set answers first; then any library failure is the
        coded refusal, raised with no chain because the library text names the file."""
        kept: DecoyError | None = None
        try:
            return step()
        except Exception as exc:
            if passes_by_type(exc) or is_memory_failure(exc):
                raise
            if isinstance(exc, DecoyError) and not isinstance(exc, FileAccessReadError):
                kept = exc
        self._identity()
        if kept is not None:
            raise kept
        raise source_refusal(
            codes.SOURCE_FILE_PARTS_UNREADABLE,
            self.table,
            f"part {position} of {total} cannot be read as Parquet",
        )

    def _measure(self) -> FooterFacts:
        pin: tuple[PartPin, ...] = self._seen["identity"]
        with self.folder.open_dir(self._policy()) as directory:
            facts = [
                self._guarded(position, len(pin), lambda n=part.name: _footer(directory, n))
                for position, part in enumerate(pin, start=1)
            ]
        return agree(self.table, facts)

    @property
    def schema(self) -> pa.Schema:
        return self.footer_facts().schema

    @property
    def num_rows(self) -> int:
        return self.footer_facts().num_rows

    def column_null_counts(self) -> dict[str, int | None]:
        return dict(self.footer_facts().null_counts)

    def _projection(self, schema: pa.Schema, columns: Sequence[str] | None) -> pa.Schema:
        if columns is None:
            return schema
        names = schema.names
        for name in columns:
            if name not in names:
                raise ValueError(f"table {name_repr(self.table)}: unknown column {name_repr(name)}")
        return pa.schema(
            [schema.field(names.index(name)) for name in columns], metadata=schema.metadata
        )

    def _part_batches(
        self,
        schema: pa.Schema,
        columns: list[str] | None,
        batch_rows: int,
        options: dict[str, Any],
        use_threads: bool,
    ) -> Iterator[pa.RecordBatch]:
        pin: tuple[PartPin, ...] = self._seen["identity"]
        projection: dict[str, Any] = {} if columns is None else {"columns": columns}
        with self.folder.open_dir(self._policy()) as directory:
            for position, part in enumerate(pin, start=1):

                def opened(name: str = part.name) -> FileHandle:
                    return directory.open_file(name)

                with (
                    self._guarded(position, len(pin), opened) as handle,
                    self._guarded(
                        position,
                        len(pin),
                        lambda h=handle: arrow_adapter.parquet_file(h, **options),
                    ) as parquet_file,
                ):
                    batches = self._guarded(
                        position,
                        len(pin),
                        lambda h=handle, f=parquet_file: arrow_adapter.iter_batches(
                            h, f, batch_size=batch_rows, use_threads=use_threads, **projection
                        ),
                    )

                    def step(source: Iterator[pa.RecordBatch] = batches) -> pa.RecordBatch | None:
                        batch = next(source, None)
                        return None if batch is None else _retag(batch, schema)

                    while (batch := self._guarded(position, len(pin), step)) is not None:
                        yield batch

    def _stream(
        self,
        batch_rows: int,
        columns: Sequence[str] | None,
        options: dict[str, Any],
        use_threads: bool = True,
    ) -> tuple[FooterFacts, Generator[pa.RecordBatch, None, None]]:
        """The set's facts and its batches. Facts and projection are settled at the call; the
        batch generator lists the folder again when it is exhausted."""
        facts = self.footer_facts()
        schema = self._projection(facts.schema, columns)
        names = None if columns is None else list(columns)

        def batches() -> Generator[pa.RecordBatch, None, None]:
            parts = self._part_batches(schema, names, batch_rows, options, use_threads)
            with contextlib.closing(parts) as opened:  # type: ignore[type-var]
                yield from _recut(opened, batch_rows)
            self._identity()

        return facts, batches()

    def iter_batches(
        self, batch_rows: int, *, columns: list[str] | None = None
    ) -> Generator[pa.RecordBatch, None, None]:
        """Yield the set's rows (or just `columns`) as batches of at most `batch_rows`."""
        return self._stream(check_batch_rows(batch_rows), columns, {})[1]

    def open_batches(
        self,
        batch_rows: int,
        *,
        pre_buffer: bool | None = None,
        buffer_size: int = 0,
        use_threads: bool = True,
        columns: Sequence[str] | None = None,
    ) -> OpenedLazyBatches:
        """Facts and a batch iterator for one read, with `LazySource.open_batches` options
        applied to each part."""
        batch_rows = check_batch_rows(batch_rows)
        options: dict[str, Any] = {}
        if pre_buffer is not None:
            options["pre_buffer"] = pre_buffer
        if buffer_size:
            options["buffer_size"] = buffer_size
        return OpenedPartsBatches(*self._stream(batch_rows, columns, options, use_threads))

    def to_table(self, columns: list[str] | None = None) -> pa.Table:
        """Read every part (or just `columns`) into memory, part by part."""
        facts = self.footer_facts()
        schema = self._projection(facts.schema, columns)
        pin: tuple[PartPin, ...] = self._seen["identity"]
        tables = []
        with self.folder.open_dir(self._policy()) as directory:
            for position, part in enumerate(pin, start=1):

                def read(name: str = part.name) -> pa.Table:
                    with directory.open_file(name) as handle:
                        table = arrow_adapter.read_unique_table(handle, columns)
                    return _retag_table(table, schema)

                tables.append(self._guarded(position, len(pin), read))
        if not schema.names:
            rows = sum(table.num_rows for table in tables)
            whole = pa.Table.from_batches([_no_columns(rows, schema)])
        else:
            whole = pa.concat_tables(tables)
        self._identity()
        return whole


__all__ = ["OpenedPartsBatches", "PartsFolder", "PartsLazySource"]
