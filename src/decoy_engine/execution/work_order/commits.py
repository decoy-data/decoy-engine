"""Gated write-back and per-run state.

Each node runs in place and in order, as on main. A creator's column (`derived`, `group_key`)
is created when its node writes it, so column order and dtype are main's.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from decoy_engine._run_threads import kernel_witness
from decoy_engine.execution._operator_registry import (
    PANDAS_ORACLE,
    RUST_POOL_SELECT,
    Observed,
    record_observed,
)
from decoy_engine.execution.work_order.compile import WorkOrder

if TYPE_CHECKING:
    import pyarrow as pa

    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.work_order.exact_outputs import ExactOutputs
    from decoy_engine.generation.pool import QualityWarning


def _is_missing(value: object) -> bool:
    return value is None or value is pd.NA or (isinstance(value, float) and value != value)


def _fits_integer_dtype(value: object, dtype: Any) -> bool:
    """Whether `value` is an integer scalar (not a bool) inside the nullable integer `dtype`.

    The bounds compare as Python integers, so nothing is cast before it is known to fit."""
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        return False
    info = np.iinfo(dtype.numpy_dtype)
    return int(info.min) <= int(value) <= int(info.max)


def _stitch_exact(
    current: pd.Series, produced: pd.Series, positions: np.ndarray[Any, Any]
) -> Any | None:
    """The column after the gated write, when `current` is a nullable integer column.

    Every produced cell is read by its own scalar kind. Integers that fit the column's dtype keep
    its width. A bool, a float (whole or not), a string or an integer outside the dtype's range
    cannot live in it: the column becomes object, every retained cell a Python int and every
    written cell exactly what the handler produced. None means `current` is not that column."""
    dtype = current.dtype
    if not (
        isinstance(dtype, pd.api.extensions.ExtensionDtype) and pd.api.types.is_integer_dtype(dtype)
    ):
        return None
    cells = [None if _is_missing(v) else v for v in produced.tolist()]
    if all(v is None or _fits_integer_dtype(v, dtype) for v in cells):
        merged = current.array.copy()
        merged[positions] = pd.array(cells, dtype=dtype)
        return merged
    boxed = current.to_numpy(dtype=object, na_value=pd.NA)
    for position, cell in zip(positions, cells, strict=True):
        boxed[position] = pd.NA if cell is None else cell
    return boxed


def stitch_rows(
    df: pd.DataFrame,
    column: str,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    *,
    exact: bool = False,
) -> None:
    """Write a handler's `produced` values for the gated rows into `df[column]` by position.

    The k-th produced value belongs to row `positions[k]`; labels play no part. An existing
    column keeps its dtype rules (`iloc` assignment), except an `exact` column (one the frame
    holds as a nullable integer for value keying): it keeps every untouched integer
    (`_stitch_exact`). A column the frame lacks (a
    creator such as `group_key`) is created with a missing value on every row the gate did not
    select, the dtype pandas gives a partial fill (`df.loc[mask, column] = ...` on main).
    """
    if column in df.columns:
        merged = _stitch_exact(df[column], produced, positions) if exact else None
        if merged is not None:
            df[column] = merged
        else:
            df.iloc[positions, df.columns.get_loc(column)] = produced.array
    else:
        df[column] = pd.Series(produced.array, index=positions).reindex(range(len(df))).array


class Selection:
    """The positions a gated handler replaced, set by `run_with_when_gate`; None = every row."""

    positions: np.ndarray[Any, Any] | None = None


class WorkOrderRun:
    """Per-run state for one `WorkOrder`; created before the first dispatch."""

    def __init__(
        self,
        order: WorkOrder,
        exact_outputs: ExactOutputs | None = None,
        exact_int_sources: dict[tuple[str, str], pa.ChunkedArray] | None = None,
    ) -> None:
        self.order = order
        # The context's saved exact integers; `dispatch` drops what a node wrote from it.
        self.exact_int_sources = exact_int_sources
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

        The columns the node wrote are dropped from the saved exact integers here, the one commit
        point of every route, so no later node keys from a source the frame no longer holds."""
        self.selection = Selection()
        with kernel_witness() as witness:
            warnings = self._call(call, node, frames, *args, **kwargs)
        self._note_backend(node, frames, witness.compiled)
        if self.exact_int_sources:
            self._release_written(node, self.exact_int_sources)
        return warnings

    def _release_written(
        self, node: WorkNode, exact_int_sources: dict[tuple[str, str], pa.ChunkedArray]
    ) -> None:
        """Forget the saved exact ints of every column the node changed.

        A gate that selected no row changed nothing, so its columns keep their source. Any other
        write, whole or partial, leaves the frame holding values the source no longer matches."""
        positions = self.selection.positions
        if node.strategy == "passthrough" or (positions is not None and not positions.size):
            return
        for column in self.order.ops[node.key].writes:
            exact_int_sources.pop((node.table, column), None)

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
