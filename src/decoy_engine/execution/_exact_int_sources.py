"""Exact integer keys for deterministic Faker, hash and composite members over integer columns that hold nulls.

pandas widens an Arrow integer column with a null to float64, and deterministic keying refuses a
float, so the job fails. Ingest therefore keeps a keyed integer column that holds a null as an
exact nullable integer (`LosslessInts.value_keyed`). The frame is the only copy of the values:
keyed handlers read it, a gated write stitches into it by position, and the canonical bytes equal
those of the same value in a null-free int64 column.

Every other reader, and the output assembler, still see such a column as float64 until a write
replaces it (`legacy_view`), so no job's other output changes.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.execution._fk_keys import LosslessInts
from decoy_engine.execution.work_order.rows import positional_frame
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.plan._types import ColumnSeed

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import StrategyContext
    from decoy_engine.execution._runner import WorkNode


def ingest_table(
    source: pa.Table,
    table: str,
    lossless: LosslessInts,
    legacy: dict[str, set[str]],
    dtypes: dict[str, dict[str, Any]],
    convert: Callable[..., pd.DataFrame],
) -> tuple[pd.DataFrame, pd.Index]:
    """`source` as the run's frame (and its kept index), every protected integer column exact.

    The columns only value keying protects that the ordinary conversion made float64 are the
    table's legacy columns: non-keyed readers and the output still see them as float64."""
    widened: set[str] = set()
    frame = convert(source, lossless.for_table(table, source), table_name=table, widened=widened)
    kept = widened & lossless.keyed_only(table, source)
    sampling_source(table, source, frame, lossless.value_keyed.get(table, ()))
    legacy[table] = set(kept)
    dtypes[table] = {c: frame[c].dtype for c in kept}
    return positional_frame(frame)


def ingest_into(
    ctx: StrategyContext,
    source: pa.Table,
    table: str,
    lossless: LosslessInts,
    convert: Callable[..., pd.DataFrame],
) -> tuple[pd.DataFrame, pd.Index]:
    """`ingest_table` for the sequential route: the table's views live on `ctx` until released."""
    return ingest_table(
        source, table, lossless, ctx.legacy_int_columns, ctx.keyed_int_dtypes, convert
    )


def release_table(ctx: StrategyContext, table: str) -> None:
    """Drop the table's column views with its frame."""
    ctx.legacy_int_columns.pop(table, None)
    ctx.keyed_int_dtypes.pop(table, None)


def ingest_tables(
    sources: Mapping[str, pa.Table], lossless: LosslessInts, convert: Callable[..., pd.DataFrame]
) -> tuple[
    dict[str, tuple[pd.DataFrame, pd.Index]], dict[str, set[str]], dict[str, dict[str, Any]]
]:
    """Every source as `ingest_table` converts it, with the legacy columns and dtypes per table."""
    legacy: dict[str, set[str]] = {}
    dtypes: dict[str, dict[str, Any]] = {}
    converted = {
        t: ingest_table(s, t, lossless, legacy, dtypes, convert) for t, s in sources.items()
    }
    return converted, legacy, dtypes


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
        cells = [float(v) if _is_exact_int(v) else v for v in series.tolist()]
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
    """`values` ready to assign to `column` for a gated write, integers exact when ingest typed it.

    Plain list assignment infers float64 beside a null and rounds an integer above 2**53; the
    integers go in as an array of the column's own nullable dtype. Anything else (a non-integer
    cell, an integer that does not fit, a column ingest did not type) is returned as it came."""
    if getattr(ctx, "gate_positions", None) is None:
        return values  # a whole-column write takes the dtype its values give it
    table_dtypes = getattr(ctx, "keyed_int_dtypes", {}).get(getattr(ctx, "current_table", ""), {})
    dtype = table_dtypes.get(column)
    if dtype is None:
        return values
    info = np.iinfo(dtype.numpy_dtype)
    for v in values:
        if _is_na(v):
            continue
        if not _is_exact_int(v) or not int(info.min) <= int(v) <= int(info.max):
            return values
    if all(_is_na(v) for v in values):
        return values  # nothing to keep exact: an all-null write keeps the writer's own type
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
        self._writes = plan.strategy != "passthrough"
        self._live_reader = scalar_reads_live(plan)
        names = set() if not self._writes or self._live_reader else legacy_columns(ctx, table)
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

    def commit_whole(
        self, df: pd.DataFrame, out: pd.DataFrame, written: Iterable[str]
    ) -> pd.DataFrame:
        """`out` from a whole-column call, with every projected column the handler did not
        write put back to `df`'s exact one. A written one takes the handler's own dtype, and so
        does each legacy column a keyed handler rewrote (`written` names its outputs)."""
        if self._writes and self._live_reader:
            for column in written:
                self.retire(column)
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


def sampling_source(
    table: str, source: pa.Table, frame: pd.DataFrame, candidates: Iterable[str]
) -> None:
    """The ingest check: each keyed column the frame holds as exact integers still matches `source`.

    Every keyed candidate that is an integer column with a null must be the same-width nullable
    integer dtype, with the source's row count and null positions. A selection that dropped a
    column from the exact set, or a conversion that moved a null, fails here, before any
    handler reads the frame. The error names the column, never a value."""
    for column in candidates:
        if column not in source.schema.names or column not in frame.columns:
            continue
        arrow_col = source.column(column)
        if not pa.types.is_integer(arrow_col.type) or arrow_col.null_count == 0:
            continue
        held = frame[column]
        ok = (
            pd.api.types.is_extension_array_dtype(held.dtype)
            and pd.api.types.is_integer_dtype(held.dtype)
            and len(held) == len(arrow_col)
            and np.array_equal(arrow_col.is_null().to_numpy(), held.isna().to_numpy())
        )
        if not ok:
            raise GenerationError(
                code=reasons.runtime.EXACT_INT_NULL_MASK_MISMATCH,
                message=(
                    f"exact integer column {column!r} of table {table!r} does not line up with "
                    "its source (dtype, row count or null positions differ); refusing to key "
                    "from it."
                ),
            )
