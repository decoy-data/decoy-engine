"""Plan check: each column declaration judged with the run's provider registry.

Whether a provider name is a composite is the registry's answer (`provider_is_composite`), and a
caller may rebind a composite name to a scalar backend. `compile_plan` holds no registry, so the
rules that depend on the binding live here, and every public entry that receives the caller's
registry calls `admit_provider_bindings` before FK grouping, seed building or route selection
(`tests/sentry/defects/test_provider_bindings_choke_point.py`). It must come that early: an FK
child takes its value from the FK dispatch, before the composite handler could see that the
bundle never writes the column, so a late refusal would let an orphan keep its source key.

The rules: a lone composite column (no `coherent_with`) is one its bundle writes or keeps, and
the GEO-KEEP group rules (`check_composite_keep`), whose group scan reads the same predicate.
Rules that hold whatever the binding (a column naming itself in `coherent_with`) stay in
`composite_wiring_consistent` at compile. The composite handler keeps its own bundle check as
defense in depth.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.generation.composite import kept_roles
from decoy_engine.plan.checks._composite_keep import check_composite_keep
from decoy_engine.plan.column_access import column_access, provider_is_composite

__all__ = ["admit_provider_bindings"]


def _check_entry(entry: Mapping[str, Any], registry: Any) -> None:
    name = entry.get("name")
    if not isinstance(name, str) or not provider_is_composite(entry.get("provider"), registry):
        return
    if entry.get("coherent_with"):
        return  # a group: compile's wiring check matches it to the provider's outputs
    access = column_access(entry, registry)
    if access.writes_unknown:
        return  # the bundle cannot be named; the handler checks it at run time
    config = entry.get("provider_config")
    kept = kept_roles(config) if isinstance(config, Mapping) else ()
    if name not in access.writes and name not in kept:
        raise ExecutionError(code=reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)


def admit_provider_bindings(config: Mapping[str, Any], registry: Any) -> None:
    """Refuse the first column declaration that the binding in `registry` cannot honor."""
    tables = config.get("tables")
    if not isinstance(tables, list):
        return
    for table in tables:
        for entry in (table.get("columns") or []) if isinstance(table, Mapping) else []:
            if isinstance(entry, Mapping):
                _check_entry(entry, registry)
    check_composite_keep(config, registry=registry)
