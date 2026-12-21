"""Exact Arrow outputs a handler records for the assembler, per run.

The frame a handler writes is pandas, which cannot hold every Arrow type. A handler whose output
is a rearrangement of its input (`shuffle`) records the rearrangement here, and the assembler
takes the output column from the source Arrow column instead of the frame copy. A gated write of a
nested column records the complete column it proved (`record_column`), because pandas cannot keep
every child of such a column exact.

An output is trusted only while no later node rewrites it, so `begin_node` (run for every node by
`WorkOrderRun.dispatch`, the one choke point) drops it by the next node's write set, and `gather`
refuses a column an earlier node wrote. A later read is different for a proven nested integer
column (EXACT-PRODUCED-INTS E3): the node may have changed a cell, so the recorded array is
dropped, but the type it proved stays as a `ProvenType`, and the assembler builds the final
frame's cells at that type. Any other output a read touches is dropped.

Leaf module: `numpy` and `pyarrow` at import time, so a strategy can import it without loading
the work-order compiler. The eligibility rule for a surviving type lives in
`decoy_engine.internal.exact_values` and is imported inside the read step, so importing this
module still loads no other Decoy module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa

if TYPE_CHECKING:
    from collections.abc import Iterable

    from decoy_engine.execution._row_errors import FailedCells
    from decoy_engine.execution.work_order.operations import ResolvedOperation


@dataclass(frozen=True)
class Gather:
    """Output row i is source row `indices[i]`."""

    indices: np.ndarray[Any, Any]


@dataclass(frozen=True)
class ExactColumn:
    """What the assembler writes for one column: the source field and the exact array."""

    field: pa.Field
    array: pa.Array | pa.ChunkedArray


@dataclass(frozen=True)
class ProvenType:
    """A proven column's Arrow field alone: a later read dropped the values and kept the type.

    The assembler builds the column from the final frame under this field."""

    field: pa.Field


@dataclass
class _Open:
    table: str
    writes: frozenset[str]
    n_rows: int


def _plain_decimal(t: pa.DataType) -> bool:
    """Parquet rejects a negative scale or a scale above the precision."""
    return pa.types.is_decimal(t) and 0 <= t.scale <= t.precision


def _sized_binary(t: pa.DataType) -> bool:
    """Parquet rejects a zero-width fixed binary."""
    return pa.types.is_fixed_size_binary(t) and t.byte_width >= 1


# Flat types only: a gather copies a value cell whole, so no hidden child, view or dictionary
# data can ride along and every writer reads the result as it reads the source.
GATHERABLE = (
    pa.types.is_boolean,
    pa.types.is_integer,
    pa.types.is_floating,
    _plain_decimal,
    pa.types.is_date,
    pa.types.is_time,
    pa.types.is_timestamp,
    pa.types.is_duration,
    pa.types.is_string,
    pa.types.is_large_string,
    pa.types.is_binary,
    pa.types.is_large_binary,
    _sized_binary,
)
# `take` joins chunks, so a 32-bit-offset column of this many value bytes would overflow.
MAX_32BIT_VALUE_BYTES = 2**31 - 1


def _gatherable(column: pa.ChunkedArray) -> bool:
    t = column.type
    if not any(is_flat(t) for is_flat in GATHERABLE) or isinstance(t, pa.ExtensionType):
        return False
    if pa.types.is_string(t) or pa.types.is_binary(t):
        data = sum(c.buffers()[2].size if c.buffers()[2] is not None else 0 for c in column.chunks)
        return data < MAX_32BIT_VALUE_BYTES
    return True


class ExactOutputs:
    """Per run. Exact Arrow outputs recorded by handlers, keyed by (table, column)."""

    def __init__(self, failed_cells: FailedCells | None = None) -> None:
        # The run's private exact failed cells, shared with the gated merge and the assembler.
        if failed_cells is None:  # the pipeline's, handed over once, else a fresh one
            from decoy_engine.execution._row_errors import take_failed_cells  # late: leaf module

            failed_cells = take_failed_cells()
        self.failed_cells = failed_cells
        self._outputs: dict[tuple[str, str], Gather | ExactColumn | ProvenType] = {}
        self._written: dict[str, set[str]] = {}
        self._all_written: set[str] = set()
        self._open: _Open | None = None
        self._op: ResolvedOperation | None = None

    def begin_node(self, op: ResolvedOperation, n_rows: int) -> None:
        table = op.table
        for column in op.writes:
            self._outputs.pop((table, column), None)
        if op.wildcard:
            self._drop_table(table)
            self._all_written.add(table)
        elif op.reads_unknown:
            for key in [k for k in self._outputs if k[0] == table]:
                self._read(key)
        else:
            for column in op.named_reads:
                self._read((table, column))
        self._op = op
        self._open = (
            _Open(table, op.writes, n_rows) if op.kind == "scalar" and not op.wildcard else None
        )

    def end_node(self) -> None:
        op, self._op, self._open = self._op, None, None
        if op is not None:
            self._written[op.table] = self._written.get(op.table, set()) | set(op.writes)

    def gather(self, table: str, column: str, indices: np.ndarray[Any, Any]) -> None:
        """Record `indices` for `column`, unless this is not a plain scalar write of its own rows."""
        node = self._open
        if (
            node is None
            or table != node.table
            or column not in node.writes
            or len(indices) != node.n_rows
            or table in self._all_written
            or column in self._written.get(table, ())
        ):
            return
        self._outputs[(table, column)] = Gather(indices)

    def record_column(self, table: str, column: str, array: pa.ChunkedArray) -> None:
        """Record the complete proven `array` for `column`, unless this is not a write of it by
        the node being dispatched, over all of its rows.

        A fresh full merge proves the rows the frame holds now, so a column an earlier node wrote
        is no bar, unlike a gather, which indexes the source."""
        node = self._open
        if (
            node is None
            or table != node.table
            or column not in node.writes
            or len(array) != node.n_rows
        ):
            return
        self._outputs[(table, column)] = ExactColumn(pa.field(column, array.type), array)

    def drop_proof(self, table: str, column: str) -> None:
        """A cell of `column` failed: a value-bearing proof of it must not reach assembly, even
        when the frame cell is already missing. The `_read` rule: an eligible proven column keeps
        its type alone, a gather or any other proof is dropped."""
        self._read((table, column))

    def set_aside(self, table: str, row: int, column: str, value: Any) -> None:
        """Keep the exact failed cell of (`table`, `row`, `column`) for quarantine."""
        self.failed_cells.keep(table, row, column, value)

    def mark_vacated(self, table: str, column: str) -> None:
        """Record that the drain made failed cells of `column` missing in the live frame."""
        self.failed_cells.vacated[table].add(column)

    def _read(self, key: tuple[str, str]) -> None:
        """Apply one read of `key` to its output: an eligible proven column keeps its type alone,
        and a gather or any other proof is dropped."""
        from decoy_engine.internal.exact_values import (  # late: this leaf imports no Decoy module
            keeps_proven_type,
        )

        output = self._outputs.get(key)
        if isinstance(output, ProvenType):
            return
        if isinstance(output, ExactColumn) and keeps_proven_type(output.field.type):
            self._outputs[key] = ProvenType(output.field)
        else:
            self._outputs.pop(key, None)

    def take_arrow_columns(
        self, table: str, source: pa.Table, frame_columns: Iterable[Any]
    ) -> dict[str, ExactColumn | ProvenType]:
        """Resolve and release the table's outputs against its source Arrow table and the final
        frame's column names.

        A recorded column or kept type is handed over as it is, whether the source holds it or the
        node created it, but only while the frame still holds that column: a proof for a column the
        frame lost would put it back. A gather needs its source column."""
        in_frame = set(frame_columns)
        resolved: dict[str, ExactColumn | ProvenType] = {}
        for key in [k for k in self._outputs if k[0] == table]:
            output = self._outputs.pop(key)
            column = key[1]
            if isinstance(output, ExactColumn | ProvenType):
                if column in in_frame:
                    resolved[column] = output
                continue
            if column not in source.schema.names:
                continue
            data = source.column(column)
            if not _gatherable(data):
                continue
            resolved[column] = ExactColumn(
                source.schema.field(column), data.take(pa.array(output.indices, pa.int64()))
            )
        return resolved

    def _drop_table(self, table: str) -> None:
        for key in [k for k in self._outputs if k[0] == table]:
            del self._outputs[key]


def is_nested_child(ctx: object) -> bool:
    """Whether `ctx` is a nested child call: it writes JSON leaves, not the outer column."""
    return bool(getattr(ctx, "nested_outer_column", ""))


def writes_whole_column(ctx: object) -> bool:
    """Whether `ctx` is a plain whole-column call. A gated copy covers only the selected rows,
    and a nested child is not the outer column. A hand-built context with neither field is whole."""
    return getattr(ctx, "gate_positions", None) is None and not is_nested_child(ctx)


def record_gather(ctx: object, column: str, indices: np.ndarray[Any, Any]) -> None:
    """Record a gather for the node being dispatched, when `ctx` is a plain whole-column call.

    A gated copy covers only the selected rows, and a nested child is not the outer column, so
    neither records. A hand-built context with no store does nothing."""
    store = getattr(ctx, "exact_outputs", None)
    if store is None or not writes_whole_column(ctx):
        return
    store.gather(getattr(ctx, "current_table", ""), column, indices)


def record_proven_column(ctx: object, column: str, array: pa.ChunkedArray) -> None:
    """Record a gated write's proven column for the node being dispatched, when `ctx` is a plain
    whole-column call. A nested child is not the outer column, and a hand-built context with no
    store does nothing."""
    store = getattr(ctx, "exact_outputs", None)
    if store is None or not writes_whole_column(ctx):
        return
    store.record_column(getattr(ctx, "current_table", ""), column, array)


__all__ = [
    "ExactColumn",
    "ExactOutputs",
    "Gather",
    "ProvenType",
    "is_nested_child",
    "record_gather",
    "record_proven_column",
    "writes_whole_column",
]
