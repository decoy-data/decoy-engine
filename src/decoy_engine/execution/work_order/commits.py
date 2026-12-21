"""Gated write-back and per-run state.

Each node runs in place and in order, as on main. A creator's column (`derived`, `group_key`)
is created when its node writes it, so column order and dtype are main's.
"""

from __future__ import annotations

from collections.abc import Callable, Collection
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._run_threads import kernel_witness
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._gated_string_guard import GatedWrite, gated_write
from decoy_engine.execution._operator_registry import (
    PANDAS_ORACLE,
    RUST_POOL_SELECT,
    Observed,
    record_observed,
)
from decoy_engine.execution.work_order.compile import WorkOrder

_MIXED_KINDS = reasons.runtime.GATED_STRING_OUTPUT_ON_NUMERIC_UNSUPPORTED

if TYPE_CHECKING:
    from decoy_engine.execution._row_errors import TableCells
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.work_order.exact_outputs import ExactOutputs
    from decoy_engine.generation.pool import QualityWarning


def stitch_rows(
    df: pd.DataFrame,
    column: str,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    *,
    table: str = "",
    strategy: str = "",
    failed: TableCells | None = None,
    recorded: Collection[int] = (),
) -> pa.ChunkedArray | None:
    """Write a handler's `produced` values for the gated rows into `df[column]` by position.

    The k-th produced value belongs to row `positions[k]`; labels play no part. The whole column
    is built and checked first (`gated_column`: retained values keep their value and kind, a
    mismatch is a coded refusal), then installed. A column the frame lacks (a creator such as
    `group_key`) is created with a missing value on every row the gate did not select.

    `recorded` names the produced positions (k) the handler recorded as failed. Only when the
    write is refused for mixing kinds, those cells are set aside into `failed` (at row
    `positions[k]`) and the write retried once; any other refusal, or a retry that still refuses,
    surfaces the original refusal and keeps nothing.

    Returns the complete proven Arrow column when the merge is nested (the caller hands it to the
    output), else None.
    """
    existing = df[column] if column in df.columns else None
    where = {"table": table, "column": column, "strategy": strategy}
    refusal: ExecutionError | None = None
    try:
        written = gated_write(existing, produced, positions, len(df), **where)
    except ExecutionError as exc:
        if not (recorded and failed is not None and exc.code == _MIXED_KINDS):
            raise
        refusal = exc
    if refusal is not None and failed is not None:
        written = _written_without(
            existing, produced, positions, len(df), recorded, failed, refusal, where
        )
    df[column] = written.frame
    return written.proof


def _written_without(
    existing: pd.Series | None,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    n_rows: int,
    recorded: Collection[int],
    failed: TableCells,
    refusal: ExecutionError,
    where: dict[str, str],
) -> GatedWrite:
    """The gated write with the recorded cells set aside, or `refusal` raised outside any handler."""
    from decoy_engine.internal.exact_values import NotRepresentableError, set_aside_cells

    written = None
    try:
        kept, cells = set_aside_cells(produced, recorded)
        written = gated_write(existing, kept, positions, n_rows, **where)
    except (NotRepresentableError, ExecutionError):
        written = None
    if written is None:
        raise refusal
    for k, array in cells.items():
        failed.cells.setdefault(int(positions[k]), {})[where["column"]] = array
    return written


class Selection:
    """The positions a gated handler replaced, set by `run_with_when_gate`; None = every row."""

    positions: np.ndarray[Any, Any] | None = None


class WorkOrderRun:
    """Per-run state for one `WorkOrder`; created before the first dispatch."""

    def __init__(
        self,
        order: WorkOrder,
        exact_outputs: ExactOutputs | None = None,
    ) -> None:
        self.order = order
        self.selection = Selection()
        self.exact_outputs = exact_outputs
        # (table, column) -> the backend that ran its node, from `dispatch` alone.
        self._backends: dict[tuple[str, str], Observed] = {}

    @property
    def backend_metrics(self) -> dict[str, Any]:
        """`{"full_frame_backends": ...}` for the nodes this run dispatched, `{}` when none ran.

        A node counts only when it selected at least one row and wrote columns: a `when` that
        matched nothing, an empty table and a passthrough node record nothing. The backend is the
        kernel that drew (the compiled index kernel, else the reference oracle), read as it ran."""
        if not self._backends:
            return {}
        columns = []
        for key in self._backends:
            entry = {"table": key[0], "column": key[1]}
            record_observed(entry, self._backends[key])
            columns.append(entry)
        return {"full_frame_backends": {"columns": columns}}

    def _note_backend(
        self, node: WorkNode, frames: dict[str, pd.DataFrame], compiled: bool
    ) -> None:
        positions = self.selection.positions
        if node.strategy == "passthrough" or not len(frames[node.table]):
            return
        if positions is not None and not positions.size:
            return
        backend = RUST_POOL_SELECT if compiled else PANDAS_ORACLE
        rows = len(frames[node.table]) if positions is None else int(positions.size)
        for column in node.columns:
            self._backends[(node.table, column)] = Observed.dispatched(backend, rows)

    def dispatch(
        self,
        call: Callable[..., list[QualityWarning]],
        node: WorkNode,
        frames: dict[str, pd.DataFrame],
        *args: Any,
        **kwargs: Any,
    ) -> list[QualityWarning]:
        """Run `call(node, frames, ...)` (the adapter's node dispatch) with a fresh selection.

        This is the one commit point of every route."""
        self.selection = Selection()
        with kernel_witness() as witness:
            warnings = self._call(call, node, frames, *args, **kwargs)
        self._note_backend(node, frames, witness.compiled)
        return warnings

    def _call(
        self,
        call: Callable[..., list[QualityWarning]],
        node: WorkNode,
        frames: dict[str, pd.DataFrame],
        *args: Any,
        **kwargs: Any,
    ) -> list[QualityWarning]:
        store = self.exact_outputs
        if store is None:
            return call(node, frames, *args, **kwargs)
        store.begin_node(self.order.ops[node.key], len(frames[node.table]))
        try:
            return call(node, frames, *args, **kwargs)
        finally:
            store.end_node()
