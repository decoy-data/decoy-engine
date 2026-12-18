"""Exact integer keys for deterministic Faker, hash and composite members over integer columns that hold nulls.

pandas widens an Arrow integer column with a null to float64, and deterministic keying
refuses a float, so the job fails. The shared frame has other readers (`when:` predicates,
derived columns, group_by siblings), so it stays as it is. The adapter instead records the
column's original Arrow values per table or chunk, and the Faker and hash handlers key from
those. The canonical bytes then equal those of the same value in a null-free int64 column.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.plan._types import ColumnSeed

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import StrategyContext
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.work_order import WorkOrder
    from decoy_engine.execution.work_order.operations import NodeKey, ResolvedOperation


def _widened_int_column(source: pa.Table, frame: pd.DataFrame, column: str) -> bool:
    """True when `column` is an Arrow integer that pandas made float64 around a null.

    An all-null or empty column is left alone: it already masks, and nothing in it needs
    an exact key.
    """
    if column not in source.schema.names or column not in frame.columns:
        return False
    arrow_col = source.column(column)
    return (
        pa.types.is_integer(arrow_col.type)
        and frame[column].dtype == np.float64
        and 0 < arrow_col.null_count < len(arrow_col)
    )


def keys_on_source_value(node: WorkNode) -> bool:
    """Whether the node draws from the source value of each of its columns, so an exact key helps.

    A deterministic scalar Faker, an ungated scalar hash (a gated hash on an integer column is
    rejected at admission) and a composite group, which keys on the tuple of all its members.
    Hash is keyed, so it needs no namespace flag. Each strategy that moves to a value key adds
    its own line here.
    """
    plan = node.plan_slice
    if node.kind == "composite":
        return True
    if node.kind != "scalar" or not isinstance(plan, ColumnSeed):
        return False
    return (node.strategy == "faker" and plan.deterministic) or (
        node.strategy == "hash" and plan.when is None
    )


def exact_int_faker_sources(
    table: str,
    source: pa.Table,
    frame: pd.DataFrame,
    nodes: Iterable[WorkNode],
    ops: Mapping[NodeKey, ResolvedOperation] | None = None,
    *,
    gate_releases_outputs: bool = False,
) -> dict[tuple[str, str], pa.ChunkedArray]:
    """Original Arrow columns of the table's value-keyed columns that pandas widened around a null.

    `nodes` are the table's work nodes in the adapter's real dispatch order. A column a
    node writes (its own column or a secondary output such as a joint mask's) no longer holds
    the converted source, so it is not registered: a stale source key can never be read. The
    write set is the node's compiled record in `ops`; a caller with no compiled order gets the
    node's own columns, as before. A composite group registers each member no earlier node has
    written, so one written member never hides the exact value of its widened sibling. With
    `gate_releases_outputs` (the adapters' call) a gated node's secondary outputs stay registered,
    and the gate releases one (`release_written_output`) only when it writes rows into it; without
    it every declared output counts as written up front.
    """
    out: dict[tuple[str, str], pa.ChunkedArray] = {}
    written: set[str] = set()
    for node in nodes:
        plan = node.plan_slice
        if keys_on_source_value(node):
            for column in node.columns:
                if column not in written and _widened_int_column(source, frame, column):
                    out[(table, column)] = source.column(column)
        written.update(node.columns)
        # With `gate_releases_outputs`, a gated node's secondary outputs stay registered: the gate
        # writes them only for the rows it selects (none writes nothing) and drops the source then.
        gated = gate_releases_outputs and isinstance(plan, ColumnSeed) and plan.when is not None
        if ops is not None and not gated:
            written |= ops[node.key].writes
    return out


def register_exact_int_sources(
    ctx: StrategyContext,
    table: str,
    source: pa.Table,
    frame: pd.DataFrame,
    order: WorkOrder,
) -> None:
    """Record the table's exact-int Faker columns on the context, for its frame's lifetime.
    The table's nodes and their writes come from the compiled `order`, so no node is resolved
    again here."""
    nodes = (n for n in order.ordered if n.table == table)
    ctx.exact_int_sources.update(
        exact_int_faker_sources(table, source, frame, nodes, order.ops, gate_releases_outputs=True)
    )


def release_written_output(ctx: StrategyContext, column: str) -> None:
    """Drop the exact source of `column` once a gated handler has written rows into it."""
    sources = getattr(ctx, "exact_int_sources", None)
    if sources:
        sources.pop((getattr(ctx, "current_table", ""), column), None)


def release_table(sources: dict[tuple[str, str], pa.ChunkedArray], table: str) -> None:
    for key in [k for k in sources if k[0] == table]:
        del sources[key]


def selected_positions(mask: pd.Series[Any]) -> np.ndarray[Any, Any]:
    """Row positions a boolean mask selects, with a missing value selecting nothing.

    This is exactly what `df.loc[mask]` selects for a nullable boolean mask.
    """
    return np.flatnonzero(mask.to_numpy(dtype=bool, na_value=False))


def gated_context(
    ctx: StrategyContext,
    column: str,
    positions: np.ndarray[Any, Any],
    source_row_count: int,
) -> StrategyContext:
    """A one-call copy of `ctx` carrying the gate's full-table row positions and row count.

    A positional strategy (categorical, REUSE Faker, windowed_date) keys each selected row on
    its full-table row, so every gated call carries the positions (C8-iii-d). A deterministic
    exact-integer Faker column also reads them, through `sampling_source`. The sinks stay shared.
    """
    # A shallow copy with gate_positions set: the gated handler sees the positions, the caller's
    # own context is untouched after it returns. `object.__setattr__` because StrategyContext is
    # frozen (the same pattern nested dispatch uses); copy.copy keeps the sinks shared, as before.
    gated = copy.copy(ctx)
    object.__setattr__(gated, "gate_positions", positions)
    object.__setattr__(gated, "source_row_count", source_row_count)
    return gated


def exact_int_arrow(
    ctx: StrategyContext,
    table: str,
    column: str,
    frame_column: pd.Series[Any] | None = None,
) -> pa.ChunkedArray | None:
    """The column's exact Arrow integers as registered, typed, or None.

    The typed array (not `sampling_source`'s object Series) keeps the source width, so a
    uint64 above 2**63 reaches the hash kernel without an inferred int64 cast. A nested child
    samples synthetic leaves under a placeholder name and never reads a real column's values.

    With `frame_column`, the snapshot is returned only when that column is its widened float
    form. REMAP re-runs a parent column's handler on a frame of orphan keys under the
    parent's own table and column name; those keys must hash from themselves.
    """
    if getattr(ctx, "nested_outer_column", ""):
        return None
    # getattr: handlers are also driven with hand-built contexts that predate this field.
    exact = getattr(ctx, "exact_int_sources", {}).get((table, column))
    if exact is None or frame_column is None:
        return exact
    if len(exact) != len(frame_column):
        return None
    widened = exact.cast(pa.float64(), safe=False).to_numpy(zero_copy_only=False)
    try:
        framed = frame_column.to_numpy(dtype=np.float64, na_value=np.nan)
    except (TypeError, ValueError):
        return None  # not numeric: this is not the widened snapshot frame
    return exact if np.array_equal(widened, framed, equal_nan=True) else None


def sampling_source(
    ctx: StrategyContext, column: str, frame_column: pd.Series[Any], *, deterministic: bool
) -> pd.Series[Any]:
    """The Series the deterministic sampler keys from: exact Arrow ints when registered.

    Python ints for valid rows and None for nulls, full length, in the frame column's index.
    The dtype is set explicitly because inference would widen to float again.
    """
    # A nested child call samples synthetic leaves under a placeholder column name; it must
    # never pick up a real column's exact integers that happen to share that name.
    nested = bool(getattr(ctx, "nested_outer_column", ""))
    key = (ctx.current_table, column)
    exact = ctx.exact_int_sources.get(key) if deterministic and not nested else None
    if exact is None:
        return frame_column
    taken = exact if ctx.gate_positions is None else exact.take(pa.array(ctx.gate_positions))
    if len(taken) != len(frame_column) or not np.array_equal(
        taken.is_null().to_numpy(), frame_column.isna().to_numpy()
    ):
        raise GenerationError(
            code=reasons.runtime.EXACT_INT_NULL_MASK_MISMATCH,
            message=(
                f"exact integer source for column {column!r} does not line up with the frame "
                "(row count or null positions differ); refusing to key from it."
            ),
        )
    return pd.Series(taken.to_pylist(), index=frame_column.index, dtype=object)
