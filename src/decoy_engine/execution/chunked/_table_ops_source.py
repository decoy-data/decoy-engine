"""The transformed table as a lazy source: the raw source read again, with the kept rows taken
by source position and the derived columns attached by result position.

Everything after routing reads it as it reads any lazy source, so the lane needs no code of its
own for table transforms.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
import pyarrow as pa

from decoy_engine.execution.chunked._table_ops_prepass import TableOpsPrepass
from decoy_engine.profile._lazy_fixed_width import OpenedFixedWidthBatches
from decoy_engine.profile._lazy_identity import (
    check_batch_rows,
    file_identity,
    refuse_if_changed,
    refuse_other_row_count,
)
from decoy_engine.profile._readers import FooterFacts, LazySource

__all__ = ["PinnedSource", "TableOpsSource", "file_identity", "run_chunk_executor"]

_Identity = tuple[int, int, int, int]
_T = TypeVar("_T")


@dataclass(frozen=True)
class PinnedSource(LazySource):
    """`raw`, refusing to hand out a table once the file is no longer the one first read. The
    whole-table route reads through it after a prepass."""

    raw: LazySource = field(kw_only=True)
    identity: _Identity = field(kw_only=True)

    @classmethod
    def of(cls, raw: LazySource, identity: _Identity) -> PinnedSource:
        return cls(Path(raw.path), raw.access, raw.field_key, raw=raw, identity=identity)

    def verify(self) -> None:
        refuse_if_changed(self.raw, self.identity, self._table_name())

    def _checked(self, read: Callable[[], _T]) -> _T:
        """`read()` of the pinned file, checked first so that a replaced file is reported as
        changed rather than as whatever its decoder says, and again afterwards."""
        self.verify()
        found = read()
        self.verify()
        return found

    @property
    def schema(self) -> pa.Schema:
        return self._checked(lambda: self.raw.schema)

    @property
    def num_rows(self) -> int:
        return self._checked(lambda: self.raw.num_rows)

    def column_null_counts(self) -> dict[str, int | None]:
        return self._checked(self.raw.column_null_counts)

    def footer_facts(self) -> FooterFacts:
        return self._checked(self.raw.footer_facts)

    def iter_batches(
        self, batch_rows: int, *, columns: list[str] | None = None
    ) -> Iterator[pa.RecordBatch]:
        self.verify()
        yield from self.raw.iter_batches(check_batch_rows(batch_rows), columns=columns)
        self.verify()

    def to_table(self, columns: list[str] | None = None) -> pa.Table:
        return self._checked(lambda: self.raw.to_table(columns))


@dataclass(frozen=True)
class TableOpsSource(PinnedSource):
    """What the ops of `prepass` make of `raw`."""

    prepass: TableOpsPrepass = field(kw_only=True)
    # For the chunk executor only; everything that judges, warns or records reads the caller's.
    executor_config: Mapping[str, Any] = field(kw_only=True, compare=False, repr=False)
    added_columns: frozenset[str] = field(kw_only=True)  # rules `executor_config` has more

    @classmethod
    def over(
        cls,
        raw: LazySource,
        identity: _Identity,
        prepass: TableOpsPrepass,
        executor_config: Mapping[str, Any],
        added_columns: frozenset[str],
    ) -> TableOpsSource:
        return cls(
            Path(raw.path),
            raw.access,
            raw.field_key,
            raw=raw,
            identity=identity,
            prepass=prepass,
            executor_config=executor_config,
            added_columns=added_columns,
        )

    @property
    def schema(self) -> pa.Schema:
        schema = self.prepass.schema
        assert schema is not None  # noqa: S101 - built from an accepted prepass only
        return schema

    @property
    def num_rows(self) -> int:
        return len(self._positions)

    @property
    def _positions(self) -> np.ndarray:
        positions = self.prepass.positions
        assert positions is not None  # noqa: S101 - built from an accepted prepass only
        return positions.to_numpy()

    def column_null_counts(self) -> dict[str, int | None]:
        return dict(self.prepass.null_counts or {})

    def footer_facts(self) -> FooterFacts:
        return FooterFacts(
            num_rows=self.num_rows,
            schema=self.schema,
            null_counts=tuple(self.column_null_counts().items()),
            row_groups=0,
            max_row_group_rows=0,
        )

    def _rows(self, batch_rows: int, schema: pa.Schema) -> Generator[pa.RecordBatch, None, None]:
        """The kept rows, reading the raw source to its end."""
        positions, derived = self._positions, self.prepass.derived
        assert derived is not None  # noqa: S101 - built from an accepted prepass only
        offset = done = 0
        self.verify()  # before the decoder reads a file that may have been replaced
        for batch in self.raw.iter_batches(batch_rows):
            upto = int(np.searchsorted(positions, offset + batch.num_rows))
            if upto > done:
                local = pa.array(positions[done:upto] - offset, pa.int64())
                columns = [
                    derived.column(name).slice(done, upto - done).combine_chunks()
                    if name in derived.column_names
                    else batch.column(name).take(local)
                    for name in schema.names
                ]
                yield pa.RecordBatch.from_arrays(columns, schema=schema)
            offset, done = offset + batch.num_rows, upto
        if offset != self.prepass.source_rows:
            refuse_other_row_count(self._table_name())
        self.verify()

    def _projection(self, columns: Sequence[str] | None) -> pa.Schema:
        if columns is None:
            return self.schema
        return pa.schema([self.schema.field(name) for name in columns])

    def iter_batches(
        self, batch_rows: int, *, columns: list[str] | None = None
    ) -> Iterator[pa.RecordBatch]:
        return self._rows(check_batch_rows(batch_rows), self._projection(columns))

    def open_batches(
        self,
        batch_rows: int,
        *,
        pre_buffer: bool | None = None,
        buffer_size: int = 0,
        use_threads: bool = True,
        columns: Sequence[str] | None = None,
    ) -> OpenedFixedWidthBatches:
        del pre_buffer, buffer_size, use_threads  # the raw source is read as it reads itself
        self.verify()
        rows = self._rows(check_batch_rows(batch_rows), self._projection(columns))
        return OpenedFixedWidthBatches(self.footer_facts(), rows)

    def to_table(self, columns: list[str] | None = None) -> pa.Table:
        schema = self._projection(columns)
        return pa.Table.from_batches(list(self._rows(65_536, schema)), schema=schema)


def run_chunk_executor(
    executor: Callable[..., tuple[Any, ...]],
    config: dict[str, Any],
    source: pa.Table | LazySource,
    **kwargs: Any,
) -> tuple[Any, ...]:
    """`executor` on `source`. A transformed source brings the config the executor needs, and the
    columns that config adds are left out of the per-column record, as on the whole-table route."""
    if not isinstance(source, TableOpsSource):
        return executor(config, source, **kwargs)
    outputs, timings, milliseconds, warnings, metrics = executor(
        dict(source.executor_config), source, **kwargs
    )
    added = source.added_columns
    route = metrics.get("chunked_route")
    if route is not None:
        columns = [c for c in route["columns"] if c["column"] not in added]
        metrics = {**metrics, "chunked_route": {**route, "columns": columns}}
    timings = tuple(t for t in timings if t.column not in added)
    return outputs, timings, milliseconds, warnings, metrics
