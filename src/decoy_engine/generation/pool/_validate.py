"""pool_capacity_pre_flight: compile-check row 7.

For every masking column with a `poolable: True` provider and a cardinality mode that gives each
distinct source value its own pool value (`unique`, `match_source_cardinality`, and a scale of 1
or more, see `keyed_set_exceeds_pool`), the pool must be able to hold the column's distinct source
values. The declared pool size is an upper bound on the distinct pool values, so a column whose
exact distinct count is larger refuses at compile with `uniqueness_impossible`.

Only a count that is certain refuses: no profile, `--no-profile`, a sampled profile or a profile
without the column defers to the sampler, which checks the built pool before any output. The
non-null row count plays no part: duplicate source values share one pool value.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine._capacity.profiled import exact_profiled_columns, profile_proves_keyed_overflow
from decoy_engine.generation.pool._errors import PoolCapacityError
from decoy_engine.generation.pool._identity import effective_pool_size


def _resolve_provider_poolable(provider: str | None) -> bool:
    """Defer-import the registry; check `poolable` on the CapabilityMatrix."""
    if provider is None:
        return False
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    if not registry.has(provider):
        return False
    return bool(registry.get_capabilities(provider).poolable)


def check_pool_capacity_pre_flight(
    config: dict[str, Any],
    profile: Any,
    *,
    on_pool_exhaustion: str = "scale_up",
    no_profile: bool = False,
) -> tuple[str, ...]:
    """Pool-backed capacity check (row 7 of compile-check ownership table).

    Raises PoolCapacityError (`uniqueness_impossible`) when a column's exact distinct source count
    exceeds its declared pool size in a mode that needs one pool value per source value. Nothing is
    deferred with a warning any more, so the returned tuple is empty; the shape stays for the
    planner. `on_pool_exhaustion` no longer changes the answer: the keyed modes either fit the
    pool or refuse before output.

    Also raises PlanCompileError (code='pool_size_location_conflict') via the shared
    `resolve_pool_size` helper when a column declares two different pool_size values.
    """
    # Deferred import keeps the generation->plan edge out of module load (matches the deferred
    # registry import in `_resolve_provider_poolable`).
    from decoy_engine.plan._pool_size import resolve_pool_size
    from decoy_engine.plan.column_access import has_when

    exact_distinct = {} if profile is None or no_profile else exact_profiled_columns(profile)

    tables_block = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    for table_entry in tables_block:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in table_entry.get("columns", []) or []:
            if not isinstance(col_entry, dict):
                continue
            mode = col_entry.get("cardinality_mode", "reuse")
            if mode not in ("unique", "match_source_cardinality", "scale_source_cardinality"):
                continue
            if not _resolve_provider_poolable(col_entry.get("provider")):
                continue
            col_name = col_entry.get("name", "?")
            # Both declaration sites; a validated config dumps top-level `pool_size` as an
            # explicit None, so the default belongs only when no site declares one.
            resolved = resolve_pool_size(col_entry, table_name=table_name, col_name=col_name)
            pool_size = effective_pool_size(resolved, {})
            profiled = exact_distinct.get((table_name, col_name))
            if profiled is not None and profile_proves_keyed_overflow(
                col_entry,
                distinct_count=profiled[0],
                dtype=profiled[1],
                pool_size=pool_size,
                gated=has_when(col_entry),
            ):
                distinct = profiled[0]
                raise PoolCapacityError(
                    code=reasons.runtime.UNIQUENESS_IMPOSSIBLE,
                    message=(
                        f"Column {table_name}.{col_name} uses cardinality_mode={mode!r} and "
                        f"needs {distinct:,} distinct pool values (one per distinct source "
                        f"value) but pool_size={pool_size:,}. Raise pool_size, or use fpe or "
                        "hash for a column that must stay unique."
                    ),
                )
    return ()
