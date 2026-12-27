"""date_shift strategy (engine-v2 S9): shift each date by a keyed offset.

Re-keyed onto S3 (S9 spec §4 row 5): the per-value offset is a day of
``[min_days, max_days]`` other than 0, picked by `offset_from_index` from
`int.from_bytes(derive(mask_key, namespace, _canonicalize_source(value))[:8],
"big") % draw_size(min_days, max_days)` (`transforms/date_shift.py`). The mask
key is the admitted secret (at least 32 bytes); there is no key-free path. Same
source date -> same shift within a namespace; byte-stable across runs. The
format is required: plan compile refuses a column without
`provider_config.date_format`, and the handler refuses it too (a column whose own declared
parse format supplies the shape is the one exception). Nothing guesses it from the cells.
Null + parse-failed positions keep their source cell in the frame.

Pattern: HKDF-SHA256 then HMAC-SHA256 keyed deterministic offset (HKDF RFC 5869; HMAC RFC 2104).

Row errors: a non-null cell that does not parse as a date is a `RowError`
(trigger "format_error") on `_row_errors.py`'s shared channel. The handler
leaves the cell as it is in the frame, and the run's row-error policy fails the
run or quarantines the row. A source null stays null and is not an error.

HC-3(a) (2026-07-17): optional `group_by` config names an ENTITY column
(e.g. `patient_id`). When set, the per-row digest input is the GROUP
column's value instead of the date value, so every row sharing a group
value gets the SAME offset and intra-entity intervals (e.g. admission ->
discharge length-of-stay) survive the shift: one shift per patient, not per
event. `group_by` is None by default, and the digest input is then
byte-identical to the pre-HC-3(a) behavior (the date value itself).

Anchor source: the anchor value is read from a PRE-MASK
snapshot threaded through `ctx.group_anchor_snapshots[(table, group_by)]`,
NOT from the live frame. Reading `df[group_by]` directly was wrong: if the
group column masks before this node (node order is lexicographic) or is
when-gated so only some of an entity's rows are rewritten, two rows of one
patient would anchor on different values (one masked, one raw) and shift
apart -- exactly the interval the feature preserves. Each adapter copies the
column pre-mask; the same requirement (immutable source value + lossless
int-with-null typing) as an FK parent key, so the same `fk_columns_for_table`
/ snapshot machinery carries it. On every SUPPORTED path a date_shift+group_by
column masks the FULL table frame (`when`, FK-participation, and `nested` are
all compile-rejected for group_by), so the snapshot -- built from that same
pre-mask frame -- shares its index exactly. The handler REQUIRES that index
identity and fails closed on any mismatch, rather than silently reindexing an
unexpected (filtered/reordered) frame -- so an unaccounted-for route becomes a
loud fail-closed error, never a silent mis-anchor. FAIL CLOSED likewise if a
configured `group_by` has no snapshot, rather than falling back to the live
(mutable) frame.

Missing group-by value policy (`_no_group_value`: a null, or a text that is
empty or only blanks): `_canonicalize_source` hard-errors on a raw
null (None) and on the float NaN sentinel pandas normally produces for a
missing object-dtype cell (see generation/pool/_canonicalize.py), so
feeding a null group value straight through would crash non-deterministically
depending on column dtype, and an empty text names no entity. Instead, a row
with no group value falls back to anchoring on ITS OWN date value (the no-`group_by` behavior for
that one row): deterministic, no crash, and such rows are *not*
forced to collide on one shared offset (each keeps its own date-derived
offset, same as an ungrouped column). The run says so: one
`date_shift_group_value_empty` warning per column counts the rows.
"""

from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.format_error_reasons import format_error_reason
from decoy_engine.contracts.strategy_requirements import requirement_missing
from decoy_engine.determinism._derive import DeriveContext
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._row_errors import RowError
from decoy_engine.execution.work_order.rows import snapshot_rows
from decoy_engine.generation.pool import canonicalize_date_days
from decoy_engine.generation.pool._canonicalize import _canonicalize_source
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.transforms.date_preserve import DatePartition, date_domain_from_config
from decoy_engine.transforms.date_shift import (
    draw_size,
    offset_from_index,
    shift_typed_days,
    shift_window,
)
from decoy_engine.transforms.dates._format_rule import date_format_problem


def _is_declared(column: str, ctx: StrategyContext) -> bool:
    return not ctx.nested_outer_column and (ctx.current_table, column) in ctx.declared_date_columns


def _required_format(
    cfg: Mapping[str, Any], column: str, ctx: StrategyContext, shape: ColumnShape | None
) -> str | None:
    """The column's `date_format`, or None when the plan proves it a date and nothing needs parsing.

    Plan compile refuses a missing format and a format that cannot write a date back (`mixed`,
    `ISO8601`, no date directive) before any read, so this is the backstop for a caller that
    reaches the handler without compile. A native date or zoned timestamp never uses a
    `date_format`, even one set by hand: the strategy reads the typed value and writes the same
    type back. A declared date column takes its shape from its declared parse format. It does not
    detect a format from the cells.
    """
    if shape is not None:
        return None
    fmt = cfg.get("date_format")
    if not requirement_missing(fmt):
        if date_format_problem(fmt, bucket=None) is not None:
            # Same rule as plan compile (`date_shift_date_format_unsupported`). It reuses the
            # runtime "needs a usable date_format" code, so the registry gains no runtime row.
            raise StrategyError(
                code=reasons.runtime.DATE_SHIFT_REQUIRES_DATE_FORMAT,
                strategy="date_shift",
                message=(
                    f"column {name_repr(ctx.nested_outer_column or column)} uses date_shift with a "
                    "date_format that cannot write a shifted date back. "
                    "Use a concrete pattern such as %Y-%m-%d."
                ),
            )
        return str(fmt)
    if _is_declared(column, ctx):
        return None
    raise StrategyError(
        code=reasons.runtime.DATE_SHIFT_REQUIRES_DATE_FORMAT,
        strategy="date_shift",
        message=(
            f"column {name_repr(ctx.nested_outer_column or column)} uses date_shift but has no "
            "provider_config.date_format."
        ),
    )


class DateShiftStrategyHandler:
    """Shift dates by a deterministic per-value offset within a bounded range, never by 0 days.

    Optional `group_by` (HC-3a): anchor the offset to a sibling entity
    column instead of the date value itself, so every date belonging to
    the same entity shifts by one consistent offset. See module docstring.
    """

    name: str = "date_shift"
    namespace_required: bool = True
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option("min_days", "int", -30),
        option("max_days", "int", 30),
        option("date_format", "str", "%Y-%m-%d", required=True),
    )
    offer_in_wizard: bool = True

    def output_arrow_type(self, provider_config: Any, source_type: Any) -> pa.DataType | None:
        """The Arrow type of every cell `run` writes: text for a text date column (a typed date column is restored from its source)."""
        return pa.string()

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        if plan.namespace is None:
            raise StrategyError(
                code=reasons.runtime.DATE_SHIFT_REQUIRES_NAMESPACE,
                strategy="date_shift",
                message=f"column {name_repr(column)} uses date_shift but has no namespace.",
            )
        cfg = provider_config_to_dict(plan.provider_config)
        shape = ctx.native_date_shape(column)
        shift_window(cfg)  # a bad window raises the registered plan error before anything else
        try:
            domain = date_domain_from_config(cfg, strategy="date_shift", shape=shape)
        except ValueError as exc:
            raise StrategyError(
                code=reasons.runtime.DATE_SHIFT_INVALID_CONFIG,
                strategy="date_shift",
                message=f"date_shift column {name_repr(column)}: provider_config.preserve_values is invalid.",
            ) from exc

        col = df[column]
        source_dtype = col.dtype
        if pd.api.types.is_extension_array_dtype(col.dtype):
            col = col.astype(object)
        _required_format(cfg, column, ctx, shape)

        # HC-3(a): group_by anchors the digest input to a sibling entity
        # column read from the PRE-MASK snapshot in ctx, not the live frame
        # (see module docstring "Anchor source"). Existence + a non-empty
        # string ref are plan-compile checks (check_date_shift_group_by_refs).
        group_by = cfg.get("group_by")
        anchor_col: pd.Series | None = None
        if group_by:
            # The snapshot must line up ROW-FOR-ROW with the frame this handler sees:
            # `snapshot_rows` reads it by position (a `when` gate and an FK-participating column
            # are compile-rejected for group_by, so the frame is the whole table) and fails closed
            # on a count mismatch instead of reindexing, so an execution route not yet supported
            # for group_by is a loud error, never a silent mis-anchor.
            snapshot = snapshot_rows(
                ctx,
                ctx.current_table,
                group_by,
                len(col),
                lambda message: StrategyError(
                    code=reasons.runtime.DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISALIGNED,
                    strategy="date_shift",
                    message=message,
                ),
            )
            if snapshot is None:
                raise StrategyError(
                    code=reasons.runtime.DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISSING,
                    strategy="date_shift",
                    message=(
                        f"column {name_repr(column)} uses date_shift group_by {name_repr(group_by)} "
                        "but no pre-mask anchor snapshot was provided for it; the "
                        "run cannot anchor the shift deterministically. This is an "
                        "adapter wiring error, not a config error."
                    ),
                )
            # `snapshot_rows` is positional, so give it the frame's labels: the partition checks the
            # companion row for row, labels included.
            anchor_col = snapshot.set_axis(col.index)
            if pd.api.types.is_extension_array_dtype(anchor_col.dtype):
                anchor_col = anchor_col.astype(object)

        # group_by is not native, but admission declines it, so the seam books the row and
        # returns None (reporting the honest python_scalar backend) rather than being gated out.
        seq = getattr(ctx, "seq_native", None)
        # A typed column reaches the seam too: its admission already read the plan shape.
        if seq is not None:
            native_out = seq.date_shift_column(
                ctx,
                df,
                column,
                namespace=plan.namespace,
                mask_key=ctx.mask_key,
                domain=domain,
            )
            if native_out is not None:
                df[column] = native_out
                return df, []

        partition = domain.partition(col, table=ctx.current_table, column=column)
        out, error_rows = _shift_rows(
            partition=partition, anchor_col=anchor_col, ctx=ctx, namespace=plan.namespace
        )
        if partition.sentinel_count:
            ctx.record_date_preserved(column, partition.sentinel_count)
        for i in error_rows:
            ctx.row_errors.append(
                RowError(
                    column=column,
                    row_index=int(i),
                    trigger="format_error",
                    reason=format_error_reason("date_shift"),
                )
            )
        if shape is ColumnShape.TIMESTAMP_TZ and isinstance(source_dtype, pd.DatetimeTZDtype):
            # Keep the source unit and zone: a list of timestamps would be inferred as ns.
            df[column] = pd.Series(out, index=col.index, dtype=source_dtype)
        else:
            df[column] = out
        return df, _empty_group_warnings(column, group_by, anchor_col, ctx)


def _no_group_value(value: Any) -> bool:
    """Whether a group cell names no entity: a null, or a text that is empty or only blanks."""
    return not value.strip() if isinstance(value, str) else bool(pd.isna(value))


def _empty_group_warnings(
    column: str, group_by: Any, anchor_col: pd.Series | None, ctx: StrategyContext
) -> list[QualityWarning]:
    """One warning with the number of rows that have no group value, or none."""
    rows = 0 if anchor_col is None else sum(map(_no_group_value, anchor_col))
    if not rows:
        return []
    return [
        QualityWarning(
            code=reasons.warning.DATE_SHIFT_GROUP_VALUE_EMPTY,
            provider="date_shift",
            column=column,
            detail={"table": ctx.current_table, "group_by": group_by, "rows": rows},
        )
    ]


def _offsets(
    values: list[Any],
    usable_idx: np.ndarray[Any, Any],
    anchor_col: pd.Series | None,
    ctx: StrategyContext,
    namespace: str,
    window: tuple[int, int],
    *,
    sources: list[bytes] | None = None,
) -> list[int]:
    """The keyed day offset of every row (0 for a row not in ``usable_idx``).

    The digest input is each usable row's own value, or its group anchor when ``group_by`` is set.
    A caller that already holds the canonical bytes of the usable rows (the typed date keys) hands
    them in ``sources`` and ``values`` only sets the row count.
    """
    # Canonical anchor bytes for usable rows only, in row order, so the
    # batched derivation sees the same sources the old per-row loop did.
    if sources is None:
        sources = _anchor_sources(values, usable_idx, anchor_col)
    # One keyed context per column: the HKDF key and the HMAC prefix are
    # constant across rows, so only the per-row finish remains.
    shifts = [0] * len(values)
    if sources:
        size = draw_size(*window)
        digests = DeriveContext.for_column(ctx.mask_key, namespace).derive_sources(
            namespace, sources
        )
        for i, d in zip(usable_idx, digests, strict=True):
            shifts[i] = offset_from_index(int.from_bytes(d[:8], "big") % size, *window)
    return shifts


def _anchor_sources(
    values: list[Any], usable_idx: np.ndarray[Any, Any], anchor_col: pd.Series | None
) -> list[bytes]:
    """The canonical digest input of each usable row, in row order: its own value, or its group
    anchor when ``group_by`` is set."""
    sources: list[bytes] = []
    for i in usable_idx:
        value = values[i]
        if anchor_col is not None:
            group_value = anchor_col.iloc[i]
            if _no_group_value(group_value):
                # Self-anchor on this row's own date value instead (see the
                # module docstring's missing group-by value policy).
                anchor = value
            else:
                # Normalize a numpy scalar (e.g. `numpy.bool_`/`numpy.int64`
                # from a null-free numpy-backed chunk) to its Python
                # equivalent, so the canonical digest input is identical
                # whether the anchor column materialized as a numpy dtype or
                # a Python-scalar object/extension dtype. Without this the
                # SAME anchor value hashes differently across a chunk
                # boundary -- null-free numpy chunk vs nullable full frame
                # (`numpy.bool_(True)` -> b"True" vs `True` -> b"\x01") --
                # breaking the deterministic parity guarantee.
                # Python scalars have no `.item()` and pass
                # through unchanged.
                anchor = group_value.item() if hasattr(group_value, "item") else group_value
        else:
            anchor = value
        sources.append(_canonicalize_source(anchor))
    return sources


def _shift_zoned(parsed: pd.Series, shifts: list[int]) -> pd.Series:
    """Move each zoned timestamp by whole calendar days in its own zone, keeping the wall clock.

    Same rule as PostgreSQL ``timestamptz + interval '1 day'`` and Java ``ZonedDateTime.plusDays``:
    add the days to the local time, then re-attach the zone. A fixed 24 hour step would move the
    time of day across a DST change. A local time that does not exist moves forward; one that
    occurs twice keeps the source row's DST flag.
    """
    tz = parsed.dt.tz
    local = parsed.dt.tz_localize(None) + pd.to_timedelta(shifts, unit="D")
    out = local.dt.tz_localize(tz, ambiguous="NaT", nonexistent="shift_forward")
    twice = out.isna() & local.notna()
    if twice.any():
        flags = [bool(parsed.iloc[i].dst()) for i in np.flatnonzero(twice.to_numpy())]
        fixed = local[twice].dt.tz_localize(
            tz, ambiguous=np.array(flags), nonexistent="shift_forward"
        )
        out = out.where(~twice, fixed)
    return out


def _shift_dates(
    *,
    partition: DatePartition,
    anchor_col: pd.Series | None,
    ctx: StrategyContext,
    namespace: str,
) -> tuple[list[Any], np.ndarray[Any, Any]]:
    """The typed-date path over the partition's rows to compute, through `shift_typed_days`.

    The partition proved every date lies inside the shifted window's reach of the calendar. A
    cell that is not a date is a row error and keeps its value. Returns one cell per row in
    ``partition.compute_rows``, in that order.
    """
    rows = partition.compute_rows
    col = partition.rest_source()
    cells = list(col)
    source_null = col.isna().to_numpy()
    usable = partition.valid[rows]
    usable_idx = np.flatnonzero(usable)
    if anchor_col is None:
        keys = canonicalize_date_days(partition.days[rows][usable])
        keyed: list[bytes] | None = [key.encode("utf-8") for key in keys.to_pylist()]
    else:
        keyed = None
    values: list[Any] = [None] * len(cells)
    if keyed is None:
        for i in usable_idx:
            values[i] = cells[i].date() if isinstance(cells[i], datetime.datetime) else cells[i]
    shifts = _offsets(
        values, usable_idx, anchor_col, ctx, namespace, _window_of(partition), sources=keyed
    )
    moved = shift_typed_days(partition=partition, offsets=np.array(shifts, dtype=np.int64))
    shifted = moved.take(pa.array(rows)).to_pylist()
    for i in usable_idx:
        cells[i] = shifted[i]
    return cells, np.flatnonzero(~usable & ~source_null)


def _window_of(partition: DatePartition) -> tuple[int, int]:
    """The ordered ``(min_days, max_days)`` window the partition was resolved with."""
    window = partition.domain.window
    if window is None:  # pragma: no cover - a date_shift domain always carries its window
        raise AssertionError("a date_shift partition carries no shift window")
    return window


def _shift_text(
    *,
    partition: DatePartition,
    anchor_col: pd.Series | None,
    ctx: StrategyContext,
    namespace: str,
) -> tuple[list[Any], np.ndarray[Any, Any]]:
    """The text or zoned path over the partition's rows to compute."""
    domain = partition.domain
    col = partition.rest_source()
    parsed = partition.rest_parsed()
    unusable = parsed.isna().to_numpy()  # null source OR unparseable date
    source_null = col.isna().to_numpy()

    # `list(col)` (not `col.iloc[i]`) keeps the iteration scalars the old
    # loop used, e.g. a Python int rather than numpy.int64 for numeric dtypes.
    values = list(col)
    shifts = _offsets(
        values, np.flatnonzero(~unusable), anchor_col, ctx, namespace, _window_of(partition)
    )

    fmt = domain.date_format
    typed = domain.shape is ColumnShape.TIMESTAMP_TZ
    # A zoned text cell keeps the UTC offset it was written with, so each offset shifts and
    # formats as its own group and a cell's output never depends on its batch. A typed zoned
    # timestamp keeps its named zone: one group, written back as timestamps.
    groups = [(np.arange(len(parsed)), parsed)] if typed else partition.rest_offset_groups()
    out: list[Any] = [None] * len(parsed)
    for positions, part in groups:
        group_shifts = [shifts[i] for i in positions]
        if isinstance(part.dtype, pd.DatetimeTZDtype):
            shifted = _shift_zoned(part, group_shifts)
        else:
            shifted = part + pd.to_timedelta(group_shifts, unit="D")
        if not typed:
            shifted = shifted.dt.strftime(fmt) if fmt else shifted.astype(str)
        for position, cell in zip(positions, shifted.to_numpy(dtype=object).tolist(), strict=True):
            out[position] = cell

    # Sprint 2 honesty pack (D7): split `unusable` into source-null (keep
    # original, no error -- unchanged behavior) vs non-null-unparseable
    # (a per-row format error; the original value is still LEFT in the
    # frame per trap T4, the pipeline-level rule guarantees it never
    # reaches the main output).
    #
    # Assemble as a Python list: pandas infers the column dtype from the
    # exact scalar objects, so unusable cells must be the very objects
    # `col.iloc[i]` returns (a boxed or np.where'd source changes the
    # dtype of all-null float32/float16, None, NaT and NA-only columns).
    for i in np.flatnonzero(unusable):
        out[i] = col.iloc[i]
    errors = np.flatnonzero(unusable & ~source_null)
    return out, errors


def _shift_rows(
    *,
    partition: DatePartition,
    anchor_col: pd.Series | None,
    ctx: StrategyContext,
    namespace: str,
) -> tuple[list[Any], np.ndarray[Any, Any]]:
    """Shift every parseable date the partition clears; return ``(cells, format_error_positions)``.

    ``cells`` covers the whole partitioned batch: a sentinel row holds its rendered source, every
    other row its computed value. Positions are within the batch. A column whose plan shape is
    native writes dates back as dates (a zoned timestamp as a timestamp), never as text.
    """
    if anchor_col is not None:
        partition.check_companion(anchor_col)
        anchor_col = anchor_col.iloc[partition.compute_rows]
    domain = partition.domain
    if domain.kind == "date":
        out, errors = _shift_dates(
            partition=partition, anchor_col=anchor_col, ctx=ctx, namespace=namespace
        )
    else:
        col = partition.rest_source()
        if len(col) == 0:  # every row is a sentinel: nothing to shift
            out, errors = [], np.zeros(0, dtype=np.int64)
        else:
            out, errors = _shift_text(
                partition=partition, anchor_col=anchor_col, ctx=ctx, namespace=namespace
            )

    if not partition.sentinel_count:
        return out, errors
    cells: list[Any] = [None] * partition.rows
    for position, value in zip(partition.compute_rows, out, strict=True):
        cells[position] = value
    for position, text in zip(
        np.flatnonzero(partition.sentinels), partition.render_sentinels(), strict=True
    ):
        cells[position] = text
    return cells, partition.compute_rows[errors]
