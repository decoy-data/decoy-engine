"""`inherit` on the streamed lane: the parent rows kept for the run, and the batch probe.

Legacy copies a parent column through `_parent_lookup.lookup_parent_values` over the finished
parent table. The stream keeps the same cells instead. While a parent table streams, the batch
assembler hands every batch of the key column and of each inherited value column to the lists
`ParentRowsRegistry.taps` names, as the Arrow array's `to_pylist()` (after the null mask and any
`output_type` cast, so a cast or decimal parent gives legacy's cell). A child's `InheritStream`
then probes each batch's `via` values against the hash index of those cells. Build and probe are
`_parent_lookup.build_parent_index` and `probe_parent_index`, the same two functions legacy
calls, so a null key, a missing key and a repeated parent key follow one rule and one code.

The index is a hash join build side (Graefe 1993; the parent plan cites DuckDB reserving the
build side from its memory manager before the probe). It lives to the end of the run and is
priced up front: `inherit_index_total` for the preflight and the public estimate, and one ledger
reservation per `(parent table, key column)` pair before the parent's first batch.
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.config import generate_columns_of
from decoy_engine.generation.pool import key_column_set, text_cell_bytes
from decoy_engine.generation.relational._inherit import inherit_edges
from decoy_engine.generation.relational._parent_lookup import (
    build_parent_index,
    lookup_scope,
    probe_parent_index,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

__all__ = [
    "InheritStream",
    "ParentRows",
    "ParentRowsRegistry",
    "inherit_cell_bytes",
    "inherit_index_bytes",
    "inherit_index_pairs",
    "inherit_index_total",
]

# A list slot. A list over-allocates by about an eighth as it grows, so a retained cell is 9
# bytes of slot plus its Python object. Each column's list adds its header, the spare slots of
# its first growth and its entry in the pair's name-to-list dict.
_SLOT_BYTES = 9
_LIST_FIXED_BYTES = 256
# The `ParentRows` object, its dicts and the `row_of` dict before its first entry.
_PAIR_FIXED_BYTES = 1024
# One `row_of` entry: the dict's index and entry arrays at their worst fill (just after a grow),
# plus the int that names the row. `test_inherit_stream` measures it (I5).
_ROW_OF_ENTRY_BYTES = 112

# (Arrow type test, size of the Python object `to_pylist()` makes for it).
_SCALAR_OBJECT_BYTES = (
    (pa.types.is_boolean, 0),  # True and False are shared singletons
    (pa.types.is_integer, sys.getsizeof(1 << 62)),
    (pa.types.is_floating, sys.getsizeof(1.5)),
    (pa.types.is_decimal, sys.getsizeof(Decimal("1.5"))),
    (pa.types.is_date, sys.getsizeof(date(2000, 1, 1))),
    (pa.types.is_timestamp, sys.getsizeof(datetime(2000, 1, 1))),
)

# One column's Arrow type and its value width in UTF-8 bytes (read only for text).
Cell = tuple[pa.DataType, float]


def inherit_cell_bytes(arrow_type: pa.DataType, payload: float) -> int:
    """Worst-case bytes one retained cell of this type holds, its list slot included.

    A scalar costs its Python object. Text, and any type with no scalar rule here, is priced as
    a text cell of `payload` UTF-8 bytes (`pool.text_cell_bytes`), which is never smaller.
    """
    for test, size in _SCALAR_OBJECT_BYTES:
        if test(arrow_type):
            return _SLOT_BYTES + size
    return _SLOT_BYTES + text_cell_bytes(int(payload))


def inherit_index_bytes(parent_rows: int, key: Cell, values: Sequence[Cell]) -> int:
    """The bytes `parent_rows` rows of one `(parent, key)` index hold: the key cells, one cell per
    inherited value column and the `row_of` entry."""
    per_row = (
        inherit_cell_bytes(*key) + sum(inherit_cell_bytes(*v) for v in values) + _ROW_OF_ENTRY_BYTES
    )
    return parent_rows * per_row + (1 + len(values)) * _LIST_FIXED_BYTES + _PAIR_FIXED_BYTES


def inherit_index_pairs(
    tables: Sequence[Mapping[str, Any]], cells: Mapping[tuple[str, str], Cell]
) -> dict[tuple[str, str], int]:
    """The index bytes of each `(parent table, key column)` an `inherit` column reads through.

    `cells` gives a column's Arrow type and value width. A column with no entry is unpriced
    and adds nothing, so the caller that cannot price it says so (the lifecycle's `unpriced`).
    """
    rows_of = {str(t["name"]): int(t.get("row_count") or 0) for t in tables}
    out: dict[tuple[str, str], int] = {}
    for (parent, key), value_columns in key_column_set(tables).inherit_values.items():
        key_cell = cells.get((parent, key))
        if key_cell is None:
            continue
        values = [cells[(parent, v)] for v in sorted(value_columns) if (parent, v) in cells]
        out[(parent, key)] = inherit_index_bytes(rows_of.get(parent, 0), key_cell, values)
    return out


def inherit_index_total(
    tables: Sequence[Mapping[str, Any]], cells: Mapping[tuple[str, str], Cell]
) -> int:
    """All inherit indexes of the plan: what the preflight and the lifecycle estimate add."""
    return sum(inherit_index_pairs(tables, cells).values())


class ParentRows:
    """The cells of one `(parent table, key column)`, aligned by parent row.

    `key_cells` and `value_cells[c]` are appended batch by batch while the parent streams.
    """

    def __init__(self, table: str, key: str, value_columns: Iterable[str]) -> None:
        self.table = table
        self.key = key
        self.key_cells: list[Any] = []
        self.value_cells: dict[str, list[Any]] = {c: [] for c in sorted(value_columns)}
        self._row_of: dict[Any, int] | None = None

    def index(self, *, where: str) -> dict[Any, int]:
        """The `row_of` build side, made at the first child that asks and kept for the run."""
        if self._row_of is None:
            self._row_of = build_parent_index(self.key_cells, where=where)
        return self._row_of


class InheritStream:
    """One `inherit` column: each row's parent value, looked up by the batch's `via` values.

    Reads the `via` column's batch from its siblings, like `WindowedDateStream`, so it has no
    `next_batch` of its own. Building it builds the index, so a repeated parent key is refused
    before the child table's first batch.
    """

    def __init__(self, rows: ParentRows, value_column: str, via: str, where: str) -> None:
        self._row_of = rows.index(where=where)
        self._cells = rows.value_cells[value_column]
        self._via = via
        self._where = where

    def next_batch(self, offset: int, size: int) -> list[Any]:
        raise ValueError("inherit needs its via batch; call next_batch_from")

    def next_batch_from(
        self, offset: int, size: int, siblings: Mapping[str, list[Any]]
    ) -> list[Any]:
        values, _found = probe_parent_index(
            self._row_of, self._cells, siblings[self._via], where=self._where
        )
        return values


class ParentRowsRegistry:
    """The run's `ParentRows` by `(parent table, key column)`, and each inherit column's source.

    Built from `key_column_set(tables).inherit_values`, the walk that already resolves `via` and
    `column`, so they are not parsed a second time. It tells the batch assembler which columns of
    a table to tap and opens each child's stream.
    """

    def __init__(self, tables: Sequence[Mapping[str, Any]]) -> None:
        self._rows = {
            pair: ParentRows(pair[0], pair[1], values)
            for pair, values in key_column_set(tables).inherit_values.items()
        }
        self._source: dict[tuple[str, str], tuple[ParentRows, str, str]] = {}
        for t in tables:
            columns = generate_columns_of(t)
            for col in columns:
                if col.get("type") != "inherit":
                    continue
                via, source = inherit_edges(str(t["name"]), columns, col)
                if via is not None and source is not None:
                    rows = self._rows[(source.source_table, source.source_key)]
                    self._source[(str(t["name"]), str(col["name"]))] = (
                        rows,
                        source.source_column,
                        via.source_column,
                    )

    @property
    def pairs(self) -> tuple[tuple[str, str], ...]:
        return tuple(self._rows)

    def taps(self, table: str) -> dict[str, list[list[Any]]]:
        """For each column of `table` an `inherit` column reads, the lists its batches go to."""
        found: dict[str, list[list[Any]]] = {}
        for (parent, _key), rows in self._rows.items():
            if parent != table:
                continue
            found.setdefault(rows.key, []).append(rows.key_cells)
            for column, cells in rows.value_cells.items():
                found.setdefault(column, []).append(cells)
        return found

    def open_stream(self, table: str, column: str) -> InheritStream:
        found = self._source.get((table, column))
        if found is None:
            raise ValueError(
                f"inherit column {table!r}.{column!r} does not resolve to a generated parent table"
            )
        rows, value_column, via = found
        return InheritStream(rows, value_column, via, lookup_scope(table, via))
