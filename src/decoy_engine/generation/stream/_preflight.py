"""Preflight of an eligible generation plan: conservative upper bounds in bytes.

Moved out of `_streamed.py` unchanged (S1b-B0) so that module stays under its line cap. The key
columns come from `generation.pool.key_column_set`, the one place that finds them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from decoy_engine.generation._bounds import (
    accumulator_bytes,
    batch_buffer_bytes,
    key_pool_bytes,
    legacy_table_bytes,
    sink_buffer_bytes,
    table_unique_peak,
)
from decoy_engine.generation._faker_pool import (
    DEFAULT_FAKER_TYPE,
    pool_eligible,
    pool_opted_out,
    pool_size_for,
)
from decoy_engine.generation.pool import (
    faker_pool_resident_bytes,
    key_column_set,
)
from decoy_engine.generation.relational import inherit_index_total
from decoy_engine.internal.faker_locale import requested_locale

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    import pyarrow as pa

    from decoy_engine.generation.stream._column_plan import TableColumnPlan


def _payloads(table: dict[str, Any], bounds: Mapping[tuple[str, str], int | None]) -> list[int]:
    return [bounds.get((table["name"], c["name"])) or 0 for c in table["generate_columns"]]


_ARROW_COLUMN_BATCH_BYTES = 3 * 64
_ARROW_BATCH_BYTES = 256


def held_stage_bytes(
    table: dict[str, Any],
    plan: TableColumnPlan,
    bounds: Mapping[tuple[str, str], int | None],
    batches: int,
) -> int:
    """Upper bound of one table's held stage, 0 when the table holds no column.

    The stage keeps the table's streamed batches until its held columns are computed. It also
    holds the kept and held values as Python lists, the largest unique working set of one held
    column, and the typed copy of the held columns. Each retained batch also pays Arrow's own
    allocation: a column array holds up to three buffers (validity, offsets, data), each padded
    to 64 bytes, and the batch carries its metadata. That cost is per batch, not per row.
    """
    if not plan.held:
        return 0
    rows = int(table.get("row_count") or 0)
    held_names = {c["name"] for c in plan.held}
    kept_names = {c["name"] for c in plan.kept}
    streamed = [c for c in table["generate_columns"] if c["name"] not in held_names]
    listed = [c for c in table["generate_columns"] if c["name"] in held_names | kept_names]
    pay = _bound_payload(bounds, table["name"])
    batch_overhead = batches * (len(streamed) * _ARROW_COLUMN_BATCH_BYTES + _ARROW_BATCH_BYTES)
    return (
        batch_overhead
        + accumulator_bytes(rows, [pay(c) for c in streamed])
        + legacy_table_bytes(rows, [pay(c) for c in listed])
        + table_unique_peak(table, pay)
        + accumulator_bytes(rows, [pay(c) for c in plan.held])
    )


def _bound_payload(
    bounds: Mapping[tuple[str, str], int | None], table: str
) -> Callable[[dict[str, Any]], int]:
    return lambda col: bounds.get((table, col["name"])) or 0


def _pooled_columns(
    table: dict[str, Any],
    instance_default_locale: str | None,
    key_columns: frozenset[tuple[str, str]],
) -> list[dict[str, Any]]:
    rows = int(table.get("row_count") or 0)
    return [
        c
        for c in table["generate_columns"]
        if c.get("type") == "faker"
        and rows > 0  # an empty table builds no pool
        and pool_eligible(
            c.get("faker_type", DEFAULT_FAKER_TYPE),
            requested_locale(c.get("locale"), instance_default_locale),
            rows,
            opted_out=pool_opted_out(c, table=table["name"], key_columns=key_columns),
        )
    ]


@dataclass
class _Plan:
    """Preflight figures for an eligible plan, all conservative upper bounds in bytes."""

    key_pools: int
    accumulators: int
    stage_peak: int
    sink_peak: int
    layouts: int = 0
    # The table-end fidelity sample of the largest table; it lives beside the buffers in either mode.
    fidelity: int = 0
    # The parent rows and hash index every `inherit` column reads through; held to the end of the run.
    inherit_indexes: int = 0

    def streaming_peak(self) -> int:
        held = self.layouts + self.key_pools + self.inherit_indexes + self.fidelity
        return held + self.stage_peak + self.sink_peak

    def resident_peak(self) -> int:
        held = self.layouts + self.key_pools + self.inherit_indexes + self.fidelity
        return held + self.accumulators + self.stage_peak


def legacy_pool_bytes(
    tables: Sequence[dict[str, Any]],
    bounds: Mapping[tuple[str, str], int | None],
    instance_default_locale: str | None,
) -> int:
    """The pool footprint the whole-table (pandas) route can build, by the streamed route's rule.

    The streamed preflight charges each table's pools at `pool_size_for(rows)`. The whole-table
    route builds the same pools, so it reserves the largest table's share on top of the table.
    """
    opt_out = key_column_set(tables).opt_out
    return max(
        (
            sum(
                faker_pool_resident_bytes(
                    pool_size_for(int(t.get("row_count") or 0)),
                    bounds.get((t["name"], c["name"])) or 0,
                )
                for c in _pooled_columns(t, instance_default_locale, opt_out)
            )
            for t in tables
        ),
        default=0,
    )


def _preflight(
    tables: Sequence[dict[str, Any]],
    bounds: Mapping[tuple[str, str], int | None],
    batch_rows_of: Callable[[dict[str, Any]], int],
    instance_default_locale: str | None,
    layouts: int = 0,
    *,
    scored_cell_bytes: Mapping[tuple[str, str], int] | None = None,
    cells: Mapping[tuple[str, str], tuple[pa.DataType, float]] | None = None,
    column_plans: Mapping[str, TableColumnPlan] | None = None,
    batches_of: Callable[[dict[str, Any]], int] | None = None,
) -> _Plan:
    """Price a streamed run.

    `scored_cell_bytes`: bytes per retained fidelity-sample cell, by (table, column).
    `cells`: (Arrow type, payload bound) per admitted column, to price inherit parent indexes.
    `column_plans`: per table, its held and kept columns. A table with held columns adds its held
    stage to that table's stage term, so the run takes the largest table's stage, not the sum.
    """
    keys = key_column_set(tables)
    referenced = keys.reference_keys
    key_total = accumulators = stage_peak = sink_peak = fidelity = 0
    for t in tables:
        rows = int(t.get("row_count") or 0)
        payloads = _payloads(t, bounds)
        batch = batch_rows_of(t)
        for c in t["generate_columns"]:
            if (t["name"], c["name"]) in referenced:
                key_total += key_pool_bytes(rows, bounds.get((t["name"], c["name"])) or 0)
        accumulators += accumulator_bytes(rows, payloads)
        pools = sum(
            faker_pool_resident_bytes(pool_size_for(rows), bounds.get((t["name"], c["name"])) or 0)
            for c in _pooled_columns(t, instance_default_locale, keys.opt_out)
        )
        n_batches = batches_of(t) if batches_of else -(-rows // max(batch, 1))
        held = (
            held_stage_bytes(t, column_plans[t["name"]], bounds, n_batches) if column_plans else 0
        )
        stage_peak = max(stage_peak, batch_buffer_bytes(payloads, batch) + pools + held)
        sink_peak = max(sink_peak, sink_buffer_bytes(payloads, batch))
    if any(c.get("type") == "statistical" for t in tables for c in t["generate_columns"]):
        # Lazy: the gate pulls in pandas and the quality package.
        from decoy_engine.generation._fidelity_gate import fidelity_peak_bytes

        fidelity = fidelity_peak_bytes(tables, scored_cell_bytes)
    indexes = inherit_index_total(tables, cells or {}) if keys.inherit_values else 0
    return _Plan(key_total, accumulators, stage_peak, sink_peak, layouts, fidelity, indexes)
