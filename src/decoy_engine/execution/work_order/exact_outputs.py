"""Exact Arrow outputs a handler records for the assembler, per run.

The frame a handler writes is pandas, which cannot hold every Arrow type. A handler whose output
is a rearrangement of its input (`shuffle`) records the rearrangement here, and the assembler
takes the output column from the source Arrow column instead of the frame copy.

An output is trusted only while no later node rewrites or reads the column, so `begin_node` (run
for every node by `WorkOrderRun.dispatch`, the one choke point) drops it by the next node's write
and read sets, and `gather` refuses a column an earlier node wrote.

Leaf module: `numpy` and `pyarrow` at import time, so a strategy can import it without loading
the work-order compiler.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa

if TYPE_CHECKING:
    from decoy_engine.execution.work_order.operations import ResolvedOperation


@dataclass(frozen=True)
class Gather:
    """Output row i is source row `indices[i]`."""

    indices: np.ndarray[Any, Any]


@dataclass(frozen=True)
class Given:
    """A finished Arrow column. Declared so the assembler input is final; nothing records one yet."""

    array: pa.Array


ExactOutput = Gather | Given


@dataclass(frozen=True)
class ExactColumn:
    """What the assembler writes for one column: the source field and the exact array."""

    field: pa.Field
    array: pa.Array | pa.ChunkedArray


@dataclass
class _Open:
    table: str
    writes: frozenset[str]
    n_rows: int


def _holds_dictionary(t: pa.DataType) -> bool:
    return pa.types.is_dictionary(t) or any(
        _holds_dictionary(t.field(i).type) for i in range(t.num_fields)
    )


class ExactOutputs:
    """Per run. Exact Arrow outputs recorded by handlers, keyed by (table, column)."""

    def __init__(self) -> None:
        self._outputs: dict[tuple[str, str], ExactOutput] = {}
        self._written: dict[str, set[str]] = {}
        self._all_written: set[str] = set()
        self._open: _Open | None = None
        self._op: ResolvedOperation | None = None

    def begin_node(self, op: ResolvedOperation, n_rows: int) -> None:
        table = op.table
        for column in op.writes:
            self._outputs.pop((table, column), None)
        if op.reads_unknown:
            self._drop_gathers(table)
        else:
            for column in op.named_reads:
                if isinstance(self._outputs.get((table, column)), Gather):
                    del self._outputs[(table, column)]
        if op.wildcard:
            for key in [k for k in self._outputs if k[0] == table]:
                del self._outputs[key]
            self._all_written.add(table)
        self._op = op
        self._open = (
            _Open(table, op.writes, n_rows) if op.kind == "scalar" and not op.wildcard else None
        )

    def end_node(self) -> None:
        op, self._op, self._open = self._op, None, None
        if op is not None:
            self._written.setdefault(op.table, set()).update(op.writes)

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

    def take_arrow_columns(self, table: str, source: pa.Table) -> dict[str, ExactColumn]:
        """Resolve and release the table's outputs against its source Arrow table."""
        resolved: dict[str, ExactColumn] = {}
        for key in [k for k in self._outputs if k[0] == table]:
            output = self._outputs.pop(key)
            column = key[1]
            if not isinstance(output, Gather) or column not in source.schema.names:
                continue
            field = source.schema.field(column)
            if _holds_dictionary(field.type):
                continue
            resolved[column] = ExactColumn(
                field, source.column(column).take(pa.array(output.indices, pa.int64()))
            )
        return resolved

    def _drop_gathers(self, table: str) -> None:
        for key in [k for k, v in self._outputs.items() if k[0] == table and isinstance(v, Gather)]:
            del self._outputs[key]


def record_gather(ctx: object, column: str, indices: np.ndarray[Any, Any]) -> None:
    """Record a gather for the node being dispatched, when `ctx` is a plain whole-column call.

    A gated copy covers only the selected rows, and a nested child is not the outer column, so
    neither records. A hand-built context with no store does nothing."""
    store = getattr(ctx, "exact_outputs", None)
    if store is None or getattr(ctx, "gate_positions", None) is not None:
        return
    if getattr(ctx, "nested_outer_column", ""):
        return
    store.gather(getattr(ctx, "current_table", ""), column, indices)


__all__ = ["ExactColumn", "ExactOutputs", "Gather", "Given", "record_gather"]
