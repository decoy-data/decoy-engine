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
from decoy_engine.execution._fk_keys import LosslessInts, to_pandas_fk_safe
from decoy_engine.execution.work_order.rows import positional_frame
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.plan._types import ColumnSeed

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import StrategyContext
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.work_order import WorkOrder
    from decoy_engine.execution.work_order.operations import NodeKey, ResolvedOperation


def ingest_table(
    source: pa.Table,
    table: str,
    lossless: LosslessInts,
    legacy: dict[str, set[str]],
    dtypes: dict[str, dict[str, Any]],
) -> tuple[pd.DataFrame, pd.Index]:
    """`source` as the run's frame (and its kept index), every protected integer column exact.

    The columns only value keying protects that the ordinary conversion made float64 are the
    table's legacy columns: non-keyed readers and the output still see them as float64."""
    widened: set[str] = set()
    frame = to_pandas_fk_safe(
        source, lossless.for_table(table, source), table_name=table, widened=widened
    )
    kept = widened & lossless.keyed_only(table, source)
    legacy[table] = set(kept)
    dtypes[table] = {c: frame[c].dtype for c in kept}
    return positional_frame(frame)


def ingest_tables(
    sources: Mapping[str, pa.Table], lossless: LosslessInts
) -> tuple[
    dict[str, tuple[pd.DataFrame, pd.Index]], dict[str, set[str]], dict[str, dict[str, Any]]
]:
    """Every source as `ingest_table` converts it, with the legacy columns and dtypes per table."""
    legacy: dict[str, set[str]] = {}
    dtypes: dict[str, dict[str, Any]] = {}
    converted = {t: ingest_table(s, t, lossless, legacy, dtypes) for t, s in sources.items()}
    return converted, legacy, dtypes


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


def _is_exact_int(value: object) -> bool:
    """An integer scalar that is not a bool (`True` is an `int` to Python, not to a column)."""
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def legacy_view(series: pd.Series[Any]) -> pd.Series[Any]:
    """The column as the ordinary conversion held it: float64 with NaN for an integer column.

    A column the engine keeps as an exact nullable integer only so value keying can read it still
    reads as float64 to every other handler, so their output does not change. An object column
    (a bool or a fraction was written beside the integers) reads its integer cells as floats and
    keeps the rest, as the float64 column did when it went to object.
    """
    dtype = series.dtype
    if isinstance(dtype, pd.api.extensions.ExtensionDtype) and pd.api.types.is_integer_dtype(dtype):
        return pd.Series(
            series.to_numpy(dtype=np.float64, na_value=np.nan), index=series.index, name=series.name
        )
    if pd.api.types.is_object_dtype(dtype):
        cells = [
            float(v) if _is_exact_int(v) else (np.nan if v is pd.NA or v is None else v)
            for v in series.tolist()
        ]
        return pd.Series(cells, index=series.index, name=series.name, dtype=object).infer_objects()
    return series


def project_legacy(df: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    """`df` with the named columns read through `legacy_view`; `df` itself is not changed.

    The projection is for a handler's input only. A column read this way is never written back
    unless the handler wrote it."""
    present = [c for c in columns if c in df.columns]
    if not present:
        return df
    view = df.copy(deep=False)
    for column in present:
        view[column] = legacy_view(df[column]).array
    return view


def scalar_reads_live(plan: ColumnSeed) -> bool:
    """Whether a scalar handler keys from the live column, so it reads no legacy projection."""
    return (plan.strategy == "faker" and plan.deterministic) or (
        plan.strategy == "hash" and plan.when is None
    )


def exact_cells(ctx: StrategyContext, column: str, values: list[Any]) -> Any:
    """`values` ready to assign to `column`, integers kept exact when ingest gave it an integer dtype.

    Plain list assignment infers float64 beside a null and rounds an integer above 2**53; the
    integers go in as an array of the column's own nullable dtype. Anything else (a non-integer
    cell, an integer that does not fit, a column ingest did not type) is returned as it came."""
    dtype = (
        getattr(ctx, "keyed_int_dtypes", {}).get(getattr(ctx, "current_table", ""), {}).get(column)
    )
    if dtype is None:
        return values
    info = np.iinfo(dtype.numpy_dtype)
    for v in values:
        if v is None or v is pd.NA or (isinstance(v, float) and v != v):
            continue
        if not _is_exact_int(v) or not int(info.min) <= int(v) <= int(info.max):
            return values
    return pd.array([None if _is_na(v) else v for v in values], dtype=dtype)


def _is_na(value: object) -> bool:
    return value is None or value is pd.NA or (isinstance(value, float) and value != value)


def legacy_columns(ctx: StrategyContext, table: str) -> set[str]:
    """The table's columns that still read as their legacy float view (empty on a bare context)."""
    return getattr(ctx, "legacy_int_columns", {}).get(table, set())


class LegacyInput:
    """One non-keyed handler call's input: `df` with the legacy-view columns read as float64.

    Only what the handler wrote is committed back (`unchanged` tells a projected sibling the
    handler left alone from one it wrote), so a projected cell never replaces an exact one.
    """

    def __init__(
        self, ctx: StrategyContext, table: str, df: pd.DataFrame, plan: ColumnSeed
    ) -> None:
        self._ctx = ctx
        self._table = table
        reads_live = plan.strategy == "passthrough" or scalar_reads_live(plan)
        names = set() if reads_live else legacy_columns(ctx, table)
        self.columns = [c for c in df.columns if c in names]
        self.view = project_legacy(df, self.columns)
        self._before = {c: self.view[c] for c in self.columns}

    def unchanged(self, frame: pd.DataFrame, column: str) -> bool:
        """Whether `column` is a projected column the handler left as it was given."""
        before = self._before.get(column)
        if before is None or column not in frame.columns:
            return False
        after = frame[column]
        return bool(after.dtype == before.dtype and after.equals(before))

    def retire(self, column: str) -> None:
        """The column's value is now what a handler wrote: it reads as its own dtype."""
        self._ctx.legacy_int_columns.get(self._table, set()).discard(column)

    def commit_whole(self, df: pd.DataFrame, out: pd.DataFrame) -> pd.DataFrame:
        """`out` from a whole-column call, with every projected column the handler did not
        write put back to `df`'s exact one. A written one takes the handler's own dtype."""
        for column in self.columns:
            if column not in out.columns:
                continue
            if self.unchanged(out, column):
                out[column] = df[column].array
            else:
                self.retire(column)
        return out


def retire_on_dtype_change(
    ctx: StrategyContext, table: str, df: pd.DataFrame, before: Mapping[str, Any]
) -> None:
    """Retire a legacy column whose dtype a finalizer changed: its dtype is now its own."""
    for column, dtype in before.items():
        if column in df.columns and df[column].dtype != dtype:
            ctx.legacy_int_columns.get(table, set()).discard(column)


def wrote_integers(produced: pd.Series[Any]) -> bool:
    """Whether a gated write put at least one integer scalar into the column.

    A bool, a float (even `1.0`) and a selection that produced only nulls are not integer writes.
    The kind is read from the cells before pandas can coerce them."""
    if pd.api.types.is_bool_dtype(produced.dtype) and not pd.api.types.is_object_dtype(
        produced.dtype
    ):
        return False
    if pd.api.types.is_integer_dtype(produced.dtype):
        return bool(produced.notna().any())
    if produced.dtype != object:
        return False
    return any(_is_exact_int(v) for v in produced.tolist())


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
