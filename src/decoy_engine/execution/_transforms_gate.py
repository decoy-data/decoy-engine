"""Config-only checks for per-table transforms.

`run_pipeline` owns transforms, so every entry point that masks a table without
going through it (the chunked runners, the native dispatcher, explicit
out-of-core) must refuse a transform-bearing table instead of dropping the ops
silently. These helpers read the config dict only; they never touch a source.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine.config import (
    DERIVED_ORIGIN,
    final_bindings,
    generate_columns_of,
    parse_ops,
    post_scan_resident_reason,
)
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.reasons import ReasonCode
from decoy_engine.validators import resident_route_reason

PER_TABLE_TRANSFORMS_PRESENT = reasons.plan.PER_TABLE_TRANSFORMS_PRESENT

__all__ = [
    "PER_TABLE_TRANSFORMS_PRESENT",
    "find_table_config",
    "post_scan_resident_for",
    "reject_any_per_table_transforms",
    "reject_per_table_transforms",
    "surviving_derived_targets",
    "transform_bearing_mask_tables",
    "transform_declared_outputs",
    "transform_output_kwargs",
]


def find_table_config(config: Mapping[str, Any], table: str) -> Mapping[str, Any] | None:
    for entry in config.get("tables") or []:
        if isinstance(entry, Mapping) and entry.get("name") == table:
            return entry
    return None


def _is_transform_bearing_mask(entry: Mapping[str, Any]) -> bool:
    # Generate-kind tables never had transforms applied (generate-side
    # transforms are out of scope), so they are not treated as bearing any.
    return bool(entry.get("transforms")) and not generate_columns_of(entry)


def transform_bearing_mask_tables(config: Mapping[str, Any]) -> frozenset[str]:
    return frozenset(
        str(entry["name"])
        for entry in config.get("tables") or []
        if isinstance(entry, Mapping)
        and isinstance(entry.get("name"), str)
        and _is_transform_bearing_mask(entry)
    )


def surviving_derived_targets(config: Mapping[str, Any], table: str) -> frozenset[str]:
    """Columns bound to a derived value after the table's ordered ops.

    The one reading of the transform lineage (`final_bindings`) for "which derive targets
    reach the output": a dropped-then-derived name survives, a derived-then-dropped name is
    gone. Admission and the output-projection check both read it here.
    """
    ops = parse_ops((find_table_config(config, table) or {}).get("transforms") or [])
    return frozenset(col for col, origin in final_bindings([], ops) if origin == DERIVED_ORIGIN)


def transform_declared_outputs(config: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Per mask table, the derive targets the output projection counts as declared outputs."""
    return {
        table: surviving_derived_targets(config, table)
        for table in sorted(transform_bearing_mask_tables(config))
    }


def transform_output_kwargs(config: Mapping[str, Any]) -> dict[str, Any]:
    """The `transform_outputs` keyword for `adapter.run`, or nothing when no table has one, so a
    job without transforms calls the adapter with the keywords it always sent."""
    declared = {t: cols for t, cols in transform_declared_outputs(config).items() if cols}
    return {"transform_outputs": declared} if declared else {}


def reject_per_table_transforms(config: Mapping[str, Any], *, table: str, route: str) -> None:
    """Raise `per_table_transforms_present` when `table` declares transforms.

    `PlanCompileError` is the type the planner already catches to fall back to
    full-frame, so the chunked gate and the planner agree without a new
    exception class.
    """
    entry = find_table_config(config, table)
    if entry is not None and _is_transform_bearing_mask(entry):
        raise PlanCompileError(
            code=PER_TABLE_TRANSFORMS_PRESENT,
            path=f"tables.{table}.transforms",
            message=(
                f"table {table!r} declares transforms; {route} would skip them. "
                "run_pipeline applies transforms over the whole table before any "
                "route reads it, so use it (or apply_table_transforms first)."
            ),
        )


def reject_any_per_table_transforms(config: Mapping[str, Any], *, route: str) -> None:
    """`reject_per_table_transforms` over every transform-bearing mask table."""
    for table in sorted(transform_bearing_mask_tables(config)):
        reject_per_table_transforms(config, table=table, route=route)


def post_scan_resident_for(
    config: Mapping[str, Any], sink: object | None = None
) -> ReasonCode | None:
    """The one place a routing site asks whether a job must stay resident for a consumer of the
    whole output: the post-scan gate, or a validator job that cannot stream (quarantine on
    `validation_fail`, a plain callable sink). Every runtime, compiler and estimator site calls
    this; a site with no sink in hand (the capacity estimate) leaves it out."""
    return post_scan_resident_reason(config) or resident_route_reason(config, sink)
