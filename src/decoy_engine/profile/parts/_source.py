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
import functools
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn, Protocol, TypeVar, cast

import pyarrow as pa

from decoy_engine._execution_error import name_repr
from decoy_engine._safe_text import is_memory_failure, passes_by_type
from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.io import open_text_parquet, read_text_table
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
    from collections.abc import Callable, Generator, Iterator, Mapping, Sequence

    from decoy_engine.fileaccess import DirHandle, FileAccess

_T = TypeVar("_T")


class PartsFolder(Protocol):
    """Where the parts of a set come from."""

    def list_parts(self, access: FileAccess) -> tuple[tuple[PartPin, ...], int]:
        """The parts as they are now, in part order, at least one; and how many other files
        the pattern leaves out."""
        ...

    def open_dir(self, access: FileAccess) -> DirHandle:
        """A handle that opens each listed part by name."""
        ...


def _retag_schema(got: pa.Schema, schema: pa.Schema) -> pa.Schema:
    """The columns a part gave, with the set's schema and field metadata. The columns are the
    reader's own selection, which may repeat a name or take a child of a nested column."""
    fields = []
    for column in got:
        same = [ours for ours in schema if ours.name == column.name]
        ours = next((f for f in same if f.type == column.type), same[0] if same else column)
        fields.append(pa.field(column.name, column.type, column.nullable, ours.metadata))
    return pa.schema(fields, metadata=schema.metadata)


def _retag(batch: pa.RecordBatch, schema: pa.Schema) -> pa.RecordBatch:
    """`batch` under the set's metadata; parts that agreed differ in nothing else."""
    if not batch.num_columns:
        return batch.replace_schema_metadata(schema.metadata)
    target = _retag_schema(batch.schema, schema)
    if batch.schema.equals(target, check_metadata=True):
        return batch
    return pa.RecordBatch.from_arrays(batch.columns, schema=target)


def _next_batch(batches: Iterator[pa.RecordBatch], schema: pa.Schema) -> pa.RecordBatch | None:
    batch = next(batches, None)
    return None if batch is None else _retag(batch, schema)


def _retag_table(table: pa.Table, schema: pa.Schema) -> pa.Table:
    if not table.num_columns:
        return table  # only its row count is used, and replacing metadata would lose it
    return pa.Table.from_arrays(table.columns, schema=_retag_schema(table.schema, schema))


def _no_columns(rows: int, schema: pa.Schema) -> pa.RecordBatch:
    """A batch of `rows` rows and no column; Arrow keeps no count when it concatenates them."""
    filler = pa.RecordBatch.from_arrays([pa.nulls(rows)], names=["filler"]).select([])
    return filler.replace_schema_metadata(schema.metadata)


def _combined(held: list[pa.RecordBatch]) -> pa.Table:
    return pa.Table.from_batches(held).combine_chunks()


def _join(held: list[pa.RecordBatch]) -> list[pa.RecordBatch]:
    """`held` as one batch, or as the several Arrow needs when one column's text or binary
    passes the 2 GiB an array holds."""
    if len(held) == 1:
        return held
    if not held[0].num_columns:
        return [_no_columns(sum(batch.num_rows for batch in held), held[0].schema)]
    return _combined(held).to_batches()


def _recut(
    batches: Iterator[pa.RecordBatch], batch_rows: int
) -> Generator[pa.RecordBatch, None, None]:
    """The same rows as batches of `batch_rows`, the last one shorter (`_join` may cut finer)."""
    held: list[pa.RecordBatch] = []
    rows = 0
    for batch in batches:
        while batch.num_rows:
            head = batch.slice(0, batch_rows - rows)
            batch = batch.slice(head.num_rows)
            held.append(head)
            rows += head.num_rows
            if rows == batch_rows:
                yield from _join(held)
                held, rows = [], 0
    if held:
        yield from _join(held)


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
class PartsLazySource(SetPin, LazyFileIdentity, LazySource):  # type: ignore[misc]  # set `_identity`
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
        parts, self._seen["unmatched"] = self.folder.list_parts(self._policy())
        return parts

    @property
    def unmatched_files(self) -> int:
        """Files of the folder that the pattern leaves out, by a listing made now."""
        self._identity()
        unmatched: int = self._seen["unmatched"]
        return unmatched

    def part_digests(self) -> list[dict[str, Any]]:
        """`name`, `fingerprint` (`sha256:` and the digest of the bytes) and `size_bytes` of every
        pinned part, in part order: the `parts` list of an evidence input entry. The set is held
        as for a read, so a later read of this source is of the files digested."""
        verify = self._data_read()
        pin: tuple[PartPin, ...] = self._seen["identity"]
        entries = []
        with self.folder.open_dir(self._policy()) as directory:
            for position, part in enumerate(pin, start=1):

                def digest(pinned: PartPin = part) -> str:
                    with directory.open_file(pinned.name) as handle, handle.open_binary() as stream:
                        found = hashlib.file_digest(cast("Any", stream), "sha256").hexdigest()
                        self._check_opened(pinned, handle)
                    return f"sha256:{found}"

                found = self._guarded(position, len(pin), digest)
                entries.append({"name": part.name, "fingerprint": found, "size_bytes": part.size})
        verify()
        return entries

    def reads(self, descriptor: Mapping[str, Any]) -> bool:
        """True when `descriptor` describes this folder and pattern."""
        return (
            descriptor.get("type") == "file"
            and descriptor.get("parts") == self.pattern
            and Path(str(descriptor.get("path"))) == self.path
        )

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

    def _footer(self, directory: DirHandle, part: PartPin) -> FooterFacts:
        with (
            directory.open_file(part.name) as handle,
            open_text_parquet(handle, self.read_as_text, self.table) as parquet_file,
        ):
            self._check_opened(part, handle)
            return footer_facts_of(parquet_file)

    def _measure(self) -> FooterFacts:
        pin: tuple[PartPin, ...] = self._seen["identity"]
        with self.folder.open_dir(self._policy()) as directory:
            facts = [
                self._guarded(position, len(pin), functools.partial(self._footer, directory, part))
                for position, part in enumerate(pin, start=1)
            ]
        return agree(self.table, facts)

    def _check_rows(self, given: int, facts: FooterFacts) -> None:
        """The end of a whole read: the set is as listed and every row of it came out."""
        self._identity()
        if given != facts.num_rows:
            raise source_refusal(
                codes.SOURCE_FILE_PARTS_UNREADABLE,
                self.table,
                "gave another number of rows than the footers of its parts state",
            )

    @property
    def schema(self) -> pa.Schema:
        return self.footer_facts().schema

    @property
    def num_rows(self) -> int:
        return self.footer_facts().num_rows

    def column_null_counts(self) -> dict[str, int | None]:
        return dict(self.footer_facts().null_counts)

    def _check_columns(self, schema: pa.Schema, columns: Sequence[str] | None) -> None:
        """A column, or a `column.child` path, that the set does not have is refused."""
        for name in columns or ():
            if name not in schema.names and name.split(".", 1)[0] not in schema.names:
                raise ValueError(f"table {name_repr(self.table)}: unknown column {name_repr(name)}")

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
                run = functools.partial(self._guarded, position, len(pin))
                with (
                    run(functools.partial(directory.open_file, part.name)) as handle,
                    run(
                        functools.partial(
                            open_text_parquet, handle, self.read_as_text, self.table, **options
                        )
                    ) as parquet_file,
                ):
                    run(functools.partial(self._check_opened, part, handle))
                    batches = run(
                        functools.partial(
                            arrow_adapter.iter_batches,
                            handle,
                            parquet_file,
                            batch_size=batch_rows,
                            use_threads=use_threads,
                            **projection,
                        )
                    )
                    step = functools.partial(_next_batch, batches, schema)
                    while (batch := run(step)) is not None:
                        yield batch

    def _stream(
        self,
        batch_rows: int,
        columns: Sequence[str] | None,
        options: dict[str, Any],
        use_threads: bool = True,
    ) -> tuple[FooterFacts, Generator[pa.RecordBatch, None, None]]:
        """The set's facts and its batches. Facts and columns are settled at the call; the
        batch generator lists the folder again and counts its rows when it is exhausted."""
        facts = self.footer_facts()
        self._check_columns(facts.schema, columns)
        names = None if columns is None else list(columns)

        def batches() -> Generator[pa.RecordBatch, None, None]:
            parts = self._part_batches(facts.schema, names, batch_rows, options, use_threads)
            given = 0
            with contextlib.closing(parts) as opened:  # type: ignore[type-var]
                for batch in _recut(opened, batch_rows):
                    given += batch.num_rows
                    yield batch
            self._check_rows(given, facts)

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
        self._check_columns(facts.schema, columns)
        pin: tuple[PartPin, ...] = self._seen["identity"]
        tables = []
        with self.folder.open_dir(self._policy()) as directory:
            if len(set(facts.schema.names)) != len(facts.schema.names):
                # A repeated name: raise what one file raises, outside the part guard.
                with directory.open_file(pin[0].name) as handle:
                    read_text_table(handle, self.read_as_text, self.table, columns)
            for position, part in enumerate(pin, start=1):

                def read(pinned: PartPin = part) -> pa.Table:
                    with directory.open_file(pinned.name) as handle:
                        table = read_text_table(handle, self.read_as_text, self.table, columns)
                        self._check_opened(pinned, handle)
                    return _retag_table(table, facts.schema)

                tables.append(self._guarded(position, len(pin), read))
        if columns is not None and not columns:
            rows = sum(table.num_rows for table in tables)
            whole = pa.Table.from_batches([_no_columns(rows, facts.schema)])
        else:
            whole = pa.concat_tables(tables)
        self._check_rows(whole.num_rows, facts)
        return whole


__all__ = ["OpenedPartsBatches", "PartsFolder", "PartsLazySource"]
