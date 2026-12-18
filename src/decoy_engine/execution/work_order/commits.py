"""Gated write-back and per-run state.

Each node runs in place and in order, as on main. A creator's column (`derived`, `group_key`)
is created when its node writes it, so column order and dtype are main's.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.execution._gated_string_guard import gated_write
from decoy_engine.execution.work_order.compile import WorkOrder

if TYPE_CHECKING:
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
) -> pa.ChunkedArray | None:
    """Write a handler's `produced` values for the gated rows into `df[column]` by position.

    The k-th produced value belongs to row `positions[k]`; labels play no part. The whole column
    is built and checked first (`gated_column`: retained values keep their value and kind, a
    mismatch is a coded refusal), then installed. A column the frame lacks (a creator such as
    `group_key`) is created with a missing value on every row the gate did not select.

    Returns the complete proven Arrow column when the merge is nested (the caller hands it to the
    output), else None.
    """
    existing = df[column] if column in df.columns else None
    written = gated_write(
        existing, produced, positions, len(df), table=table, column=column, strategy=strategy
    )
    df[column] = written.frame
    return written.proof


class Selection:
    """The positions a gated handler replaced, set by `run_with_when_gate`; None = every row."""

    positions: np.ndarray[Any, Any] | None = None


class WorkOrderRun:
    """Per-run state for one `WorkOrder`; created before the first dispatch."""

    def __init__(self, order: WorkOrder, exact_outputs: ExactOutputs | None = None) -> None:
        self.order = order
        self.selection = Selection()
        self.exact_outputs = exact_outputs

    def dispatch(
        self,
        call: Callable[..., list[QualityWarning]],
        node: WorkNode,
        frames: dict[str, pd.DataFrame],
        *args: Any,
        **kwargs: Any,
    ) -> list[QualityWarning]:
        """Run `call(node, frames, ...)` (the adapter's node dispatch) with a fresh selection."""
        self.selection = Selection()
        store = self.exact_outputs
        if store is None:
            return call(node, frames, *args, **kwargs)
        store.begin_node(self.order.ops[node.key], len(frames[node.table]))
        try:
            return call(node, frames, *args, **kwargs)
        finally:
            store.end_node()
