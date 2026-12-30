"""Table inputs: the one seam through which `subset/` reads a table's key columns.

Three physical kinds sit behind `TableInput`: a resident Arrow table, a lazy batch source
(Parquet or CSV) and a Parquet path. Types are the real Arrow types; nothing here casts a key,
so a text CSV key against an integer Parquet key is refused by preflight, not coerced. These
classes hold the only path-based Parquet reads in the package (`tests/sentry/test_subset_inputs.py`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol, runtime_checkable

import numpy as np
import polars as pl
import pyarrow as pa

from decoy_engine import fileaccess
from decoy_engine.config._entry_names import refuse_name
from decoy_engine.fileaccess import FileHandle, FileRequest, FileRole
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.fileaccess.adapters import polars as polars_adapter
from decoy_engine.io import open_text_parquet
from decoy_engine.profile import LazySource
from decoy_engine.subset._keys import RI
from decoy_engine.subset._types import SubsetSource

_BATCH_ROWS = 65_536


@runtime_checkable
class TableInput(Protocol):
    name: str

    @property
    def polars_schema(self) -> pl.Schema: ...

    @property
    def num_rows(self) -> int: ...

    def key_frame(self, columns: Sequence[str]) -> pl.DataFrame:
        """The `RI` row-index column plus `columns`, in the order given. No columns: an
        `RI`-only frame of `num_rows` rows."""
        ...


def _index_only(rows: int) -> pl.DataFrame:
    return pl.DataFrame({RI: pl.int_range(rows, dtype=pl.UInt32, eager=True)})


def _with_index(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.with_row_index(RI)


class ResidentInput:
    def __init__(self, name: str, table: pa.Table) -> None:
        self.name = name
        self._table = table

    @property
    def polars_schema(self) -> pl.Schema:
        return pl.from_arrow(self._table.slice(0, 0)).schema  # type: ignore[union-attr]

    @property
    def num_rows(self) -> int:
        return self._table.num_rows

    def key_frame(self, columns: Sequence[str]) -> pl.DataFrame:
        if not columns:
            return _index_only(self.num_rows)
        return _with_index(pl.from_arrow(self._table.select(list(columns))))  # type: ignore[arg-type]


class LazyInput:
    """Reads through the policy the source captured when it was built, never `current()`."""

    def __init__(self, name: str, source: LazySource, batch_rows: int = _BATCH_ROWS) -> None:
        self.name = name
        self._source = source
        self._batch_rows = batch_rows

    @property
    def polars_schema(self) -> pl.Schema:
        return pl.from_arrow(self._source.schema.empty_table()).schema  # type: ignore[union-attr]

    @property
    def num_rows(self) -> int:
        return self._source.num_rows

    def key_frame(self, columns: Sequence[str]) -> pl.DataFrame:
        if not columns:
            return _index_only(self.num_rows)
        cols = list(columns)
        batches = list(self._source.iter_batches(self._batch_rows, columns=cols))
        schema = pa.schema([self._source.schema.field(c) for c in cols])
        table = pa.Table.from_batches(batches, schema=schema).select(cols)
        return _with_index(pl.from_arrow(table))  # type: ignore[arg-type]


class ParquetPathInput:
    """A Parquet file opened under the installed policy. The config position is
    `subset.sources.<table>.path`, never the path itself."""

    def __init__(self, name: str, source: SubsetSource) -> None:
        self.name = name
        self.source = source

    def _open(self) -> FileHandle:
        return fileaccess.current().open_read(
            FileRequest(
                FileRole.SUBSET_INPUT, "read", self.source.path, f"subset.sources.{self.name}.path"
            )
        )

    def _open_text(self, handle: FileHandle) -> Any:
        return open_text_parquet(handle, self.source.read_as_text, self.name)

    def _text_rows(
        self, columns: Sequence[str] | None, indices: Sequence[int] | None = None
    ) -> pl.DataFrame:
        """The file's rows, or those at `indices`, in file order. Each batch is cast before Polars
        sees it, because a stored decimal can be wider than Polars holds."""
        wanted = None if indices is None else np.unique(np.asarray(indices, dtype=np.int64))
        kept: list[pa.RecordBatch] = []
        with self._open() as handle, self._open_text(handle) as file:
            names = file.schema_arrow.names if columns is None else list(columns)
            first = 0
            for batch in arrow_adapter.iter_batches(
                handle, file, batch_size=_BATCH_ROWS, columns=names
            ):
                rows = batch.num_rows
                if wanted is not None:
                    low, high = np.searchsorted(wanted, [first, first + rows])
                    batch = batch.take(pa.array(wanted[low:high] - first, pa.int64()))
                kept.append(batch)
                first += rows
            schema = pa.schema([file.schema_arrow.field(name) for name in names])
        return pl.from_arrow(pa.Table.from_batches(kept, schema=schema))  # type: ignore[return-value]

    @property
    def polars_schema(self) -> pl.Schema:
        with self._open() as handle:
            if not self.source.read_as_text:
                return polars_adapter.collect_schema(handle, polars_adapter.scan_parquet(handle))
            with self._open_text(handle) as file:
                return pl.from_arrow(file.schema_arrow.empty_table()).schema  # type: ignore[union-attr]

    @property
    def num_rows(self) -> int:
        with self._open() as handle:
            if self.source.read_as_text:
                with self._open_text(handle) as file:
                    return int(file.metadata.num_rows)
            counted = polars_adapter.collect(
                handle, polars_adapter.scan_parquet(handle).select(pl.len())
            )
        return int(counted.item())

    def key_frame(self, columns: Sequence[str]) -> pl.DataFrame:
        if self.source.read_as_text:
            return _with_index(self._text_rows(columns)) if columns else _index_only(self.num_rows)
        with self._open() as handle:
            lazy = polars_adapter.scan_parquet(handle).with_row_index(RI)
            return polars_adapter.collect(handle, lazy.select([RI, *columns]))

    def filtered_frame(self, indices: Sequence[int]) -> pl.DataFrame:
        """The rows at `indices`, in file order, without the index column."""
        if self.source.read_as_text:
            return self._text_rows(None, indices)
        with self._open() as handle:
            lazy = polars_adapter.scan_parquet(handle).with_row_index(RI)
            return polars_adapter.collect(
                handle, lazy.filter(pl.col(RI).is_in(list(indices))).drop(RI)
            )


def as_input(name: str, value: object) -> TableInput:
    """Wrap one supplied table; an input already wrapped passes through unchanged. Anything
    but the known kinds is a programming error."""
    refuse_name(name, "a table name among the subset sources")
    # The concrete kinds go first: before Python 3.12 a protocol isinstance reads every property,
    # and `ParquetPathInput`'s properties open the file.
    if isinstance(value, (ResidentInput, LazyInput, ParquetPathInput)):
        return value
    if isinstance(value, pa.Table):
        return ResidentInput(name, value)
    if isinstance(value, LazySource):
        return LazyInput(name, value)
    if isinstance(value, SubsetSource):
        return ParquetPathInput(name, value)
    if isinstance(value, TableInput):
        return value
    raise TypeError(f"table {name!r}: unsupported subset input type {type(value).__name__}")
