"""Exact integer keys for deterministic Faker, hash and composite members over integer columns that hold nulls.

pandas widens an Arrow integer column with a null to float64, and deterministic keying refuses a
float, so the job fails. Ingest therefore keeps a keyed integer column that holds a null as an
exact nullable integer (`LosslessInts.value_keyed`). The frame is the only copy of the values:
keyed handlers read it and the canonical bytes equal those of the same value in a null-free int64
column. A column a `when:`-gated write targets is exact for its own reason (`when_read`), so the
gate's one merge (`gated_write`) owns it and it is never a legacy column.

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
from decoy_engine.secret_providers._requirements import formula_config_draws

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import StrategyContext
    from decoy_engine.execution._runner import WorkNode


def ingest_table(
    source: pa.Table,
    table: str,
    lossless: LosslessInts,
    legacy: dict[str, set[str]],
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
    return positional_frame(frame)


def ingest_into(
    ctx: StrategyContext,
    source: pa.Table,
    table: str,
    lossless: LosslessInts,
    convert: Callable[..., pd.DataFrame],
) -> tuple[pd.DataFrame, pd.Index]:
    """`ingest_table` for the sequential route: the table's views live on `ctx` until released."""
    return ingest_table(source, table, lossless, ctx.legacy_int_columns, convert)


def release_table(ctx: StrategyContext, table: str) -> None:
    """Drop the table's column views with its frame."""
    ctx.legacy_int_columns.pop(table, None)


def ingest_tables(
    sources: Mapping[str, pa.Table], lossless: LosslessInts, convert: Callable[..., pd.DataFrame]
) -> tuple[dict[str, tuple[pd.DataFrame, pd.Index]], dict[str, set[str]]]:
    """Every source as `ingest_table` converts it, with the legacy columns per table."""
    legacy: dict[str, set[str]] = {}
    converted = {t: ingest_table(s, t, lossless, legacy, convert) for t, s in sources.items()}
    return converted, legacy


def keys_on_source_value(node: WorkNode) -> bool:
    """Whether the node draws from the source value of each of its columns, so an exact key helps.

    A scalar that `scalar_reads_live` names (the one owner of that test: a deterministic Faker, an
    ungated hash, `code_set` or a drawing formula) and a composite group, which keys on the tuple of all its members. Each
    strategy that moves to a value key is added to `scalar_reads_live`.
    """
    plan = node.plan_slice
    if node.kind == "composite":
        return True
    if node.kind != "scalar" or not isinstance(plan, ColumnSeed):
        return False
    return scalar_reads_live(plan)


def legacy_view(series: pd.Series[Any]) -> pd.Series[Any]:
    """The column as the ordinary conversion held it: float64 with NaN for an integer column.

    A column the engine keeps as an exact nullable integer only so value keying can read it still
    reads as float64 to every other handler, so their output does not change. Any other dtype is
    returned as it is: a write retires the column, and a gated write never targets one (its targets
    ingest exact through `LosslessInts.when_read`).
    """
    dtype = series.dtype
    if isinstance(dtype, pd.api.extensions.ExtensionDtype) and pd.api.types.is_integer_dtype(dtype):
        return pd.Series(
            series.to_numpy(dtype=np.float64, na_value=np.nan), index=series.index, name=series.name
        )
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
    """Whether a scalar handler keys from the live column, so it reads no legacy projection.

    A deterministic faker, an ungated hash, `code_set` in either mode (it reads only its own
    column, so `7` beside a null keys as `"7"`, not `"7.0"`), and a formula that names a draw
    function (it keys and evaluates on the value, so `len(str(value))` of `7` is 1, never 3)."""
    return (
        (plan.strategy == "faker" and plan.deterministic)
        or (plan.strategy == "hash" and plan.when is None)
        or plan.strategy == "code_set"
        or (plan.strategy == "formula" and formula_config_draws(dict(plan.provider_config)))
    )


def legacy_columns(ctx: StrategyContext, table: str) -> set[str]:
    """The table's columns that still read as their legacy float view (empty on a bare context)."""
    return getattr(ctx, "legacy_int_columns", {}).get(table, set())


class LegacyInput:
    """One non-keyed handler call's input: `df` with the legacy-view columns read as float64.

    Every resolved output is committed as written; for a projected sibling, `unchanged` tells
    one the handler left alone from one it wrote, so a projected cell never replaces an exact one.
    """

    def __init__(
        self,
        ctx: StrategyContext,
        table: str,
        df: pd.DataFrame,
        plan: ColumnSeed,
        keep_exact: Iterable[str] = (),
    ) -> None:
        self._ctx = ctx
        self._table = table
        self._writes = plan.strategy != "passthrough"
        self._live_reader = scalar_reads_live(plan)
        names = set() if not self._writes or self._live_reader else set(legacy_columns(ctx, table))
        names -= set(keep_exact)  # a gated write's targets: the merge reads them exact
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
        legacy_columns(self._ctx, self._table).discard(column)

    def commit_whole(
        self, df: pd.DataFrame, out: pd.DataFrame, written: Iterable[str]
    ) -> pd.DataFrame:
        """`out` from a whole-column call. Each resolved output (`written`) is the handler's
        write and keeps its own dtype, even when it equals the projection: a redaction to the
        projected float must not bring back the distinct source integers under it. Only a
        projected sibling the handler left unwritten is put back to `df`'s exact column."""
        outputs = set(written) if self._writes else set()
        for column in outputs:
            self.retire(column)
        for column in self.columns:
            if column in outputs or column not in out.columns:
                continue
            if self.unchanged(out, column):
                out[column] = df[column].array
            else:
                self.retire(column)
        return out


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
