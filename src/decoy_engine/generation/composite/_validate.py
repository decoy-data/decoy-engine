"""composite_wiring_consistent: compile-check row 8 (engine-v2 S8).

Per S8 spec §6 + cross-sprint contracts §4 row 8. For every column declaring
`coherent_with: [<col>, ...]`:

1. Each referenced column exists in the same table.
2. All columns in the coherent group route through the SAME provider (the
   composite named in the `provider` field).
3. That provider is bound as a composite, and its canonical output_columns match the
   (sorted) coherent group. Whether it is a composite and what it writes come from the config's
   resolved `ProviderBindings`, so the registry of the run decides, not the catalogue.
4. The NamespaceRegistry binds the whole `(table, sorted(group))` tuple to one
   namespace (the whole-tuple form per R7; the S2 composite-auto-binding step
   creates this binding).

Raises `PlanCompileError(code='composite_wiring_inconsistent')` with a path
pointing at the offending column. Follows the established compile-check pattern
(raise on failure; row 5 `composite_columns_length_match` handles basic length
match, this is the wiring-correctness layer on top). Lives here and is wired
into `decoy_engine.plan.compile_plan` (S10 consolidates the check registry; it
does not re-implement, per R11).

Config model: a composite column declares `provider: <composite_name>` +
`coherent_with: [...]`; it does NOT use the per-column `deterministic` flag
(the composite owns determinism via generate_bundle, routed by S9), so rows 3
and 9 are unaffected.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine.generation.composite._factory import COMPOSITES
from decoy_engine.plan._errors import PlanCompileError, refusal_error

if TYPE_CHECKING:
    from decoy_engine.plan.column_access import ProviderBindings
    from decoy_engine.relationships._namespace import NamespaceRegistry

# composite_name -> its canonical output_columns, sorted, read from the one descriptor table. A
# composite whose outputs the config declares (composite_custom) has no fixed set. These name the
# catalogue for messages and tests; the wiring decision reads the resolved bindings.
_COMPOSITE_OUTPUT_COLUMNS: dict[str, tuple[str, ...]] = {
    name: d.output_columns for name, d in COMPOSITES.items() if not d.variable_output
}

# composite_custom is variable-length; its output_columns are the coherent
# group itself (declared in the YAML). The wiring check skips the
# group-vs-output-columns equality check for this composite.
_VARIABLE_OUTPUT_COMPOSITES: frozenset[str] = frozenset(
    name for name, d in COMPOSITES.items() if d.variable_output
)


def composite_wiring_consistent(
    config: dict[str, Any], registry: NamespaceRegistry, bindings: ProviderBindings
) -> None:
    """Compile-check row 8: validate composite (coherent_with) wiring.

    `bindings` are the config's provider bindings under the registry the plan is compiled for."""
    tables = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    for table_entry in tables:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        columns: dict[str, dict[str, Any]] = {
            c["name"]: c
            for c in table_entry.get("columns", []) or []
            if isinstance(c, dict) and "name" in c
        }
        for col_name, col_entry in columns.items():
            coherent = [c for c in (col_entry.get("coherent_with") or []) if isinstance(c, str)]
            if col_name in coherent:
                # coherent_with lists the other members of the group; naming the column itself
                # would hide the head from the group.
                at = config_root_position(
                    "tables", Name(table_name), "columns", Name(col_name), "coherent_with"
                )
                refusal = config_refusal(at, Problem.NOT_ALLOWED)
                raise refusal_error(reasons.plan.COMPOSITE_WIRING_INCONSISTENT, refusal)
            if not coherent:
                # A lone column is no group. Its binding refuses it when its provider is a
                # composite that does not write it.
                continue
            path = f"tables.{table_name}.columns.{col_name}.coherent_with"

            # 1. Each referenced column exists in the same table.
            for ref in coherent:
                if ref not in columns:
                    raise PlanCompileError(
                        code=reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                        path=path,
                        message=(
                            f"Column {table_name}.{col_name} is coherent_with {ref!r}, "
                            f"which does not exist in table {table_name!r}."
                        ),
                    )

            group = tuple(sorted({col_name, *coherent}))

            # 2. All columns in the group route through the same provider.
            providers = {columns[c].get("provider") for c in group}
            if len(providers) != 1:
                raise PlanCompileError(
                    code=reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                    path=path,
                    message=(
                        f"Coherent group {group} in table {table_name!r} routes through "
                        f"multiple providers {sorted(str(p) for p in providers)!r}; every "
                        "column in a composite group must declare the same composite provider."
                    ),
                )
            provider = next(iter(providers))

            # 3. Provider is bound as a composite whose output_columns match the group.
            #    composite_custom (MG-4) is variable-length: its output_columns
            #    ARE the coherent group, so the group-vs-output-columns check
            #    is skipped for it.
            known_composites = sorted(
                set(_COMPOSITE_OUTPUT_COLUMNS) | set(_VARIABLE_OUTPUT_COMPOSITES)
            )
            bound = bindings.of(table_name, col_name)
            if bound is None or not bound.composite:
                raise PlanCompileError(
                    code=reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                    path=f"tables.{table_name}.columns.{col_name}.provider",
                    message=(
                        f"Column {table_name}.{col_name} declares coherent_with but its "
                        f"provider {provider!r} is not a composite generator "
                        f"({known_composites!r})."
                    ),
                )
            if bound.outputs is not None:
                # The masked group is what the provider's write declaration says it writes: its
                # outputs, less any role the group keeps (a column the group reads, never writes).
                expected = tuple(sorted(bound.writes)) if bound.writes else bound.outputs
                if expected != group:
                    raise PlanCompileError(
                        code=reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                        path=path,
                        message=(
                            f"Composite {provider!r} writes columns {expected!r} but the "
                            f"coherent group in {table_name!r} is {group!r}; they must match."
                        ),
                    )

            # 4. The registry binds the whole (table, sorted(group)) tuple.
            if registry.for_column(table_name, group) is None:
                raise PlanCompileError(
                    code=reasons.plan.COMPOSITE_WIRING_INCONSISTENT,
                    path=path,
                    message=(
                        f"Composite group ({table_name!r}, {group!r}) has no namespace "
                        "binding. build_namespace_registry should auto-bind the whole "
                        "output-column tuple to one namespace."
                    ),
                )


__all__: list[str] = ["composite_wiring_consistent"]
