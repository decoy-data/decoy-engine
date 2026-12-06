"""Which plans may mix streamed and held columns, and which columns of a table are which.

A column the admission declines is "held": its values come from the legacy per-column function,
once per table. Mixing is allowed only through an allowlist. A new decline code, kind or reader
is not on it, so such a plan stays on the legacy route until someone adds the case with a test.
The deny-list form of this rule failed review twice, each time on a held column that another part
of the run read through a path nobody had listed.

`HELD_CODES` and `HELD_KINDS` are the two lists. `plan_needs_legacy` applies them with the
column-read rules, and `plan_table_columns` splits one table into its held and kept columns.
Nothing here calls the generator; no run reads this module until the per-column route lands.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from decoy_engine.config import (
    generate_columns_of,
    is_per_parent_aggregate,
    iter_generate_input_refs,
)
from decoy_engine.generation._admission import faker_is_built_in
from decoy_engine.generation.pool._key_columns import key_column_set
from decoy_engine.generation.stream._siblings import sibling_input

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from faker import Faker

    from decoy_engine.generation._admission import ColumnAdmission, PlanAdmission

__all__ = [
    "HELD_CODES",
    "HELD_KINDS",
    "TableColumnPlan",
    "plan_needs_legacy",
    "plan_table_columns",
]

# `gen_legacy_unique_pair` is left out on purpose: a valid pair is two `reference` columns, which
# no held kind covers, so a pair can never be held.
HELD_CODES = frozenset(
    {
        "gen_legacy_unique",
        "gen_legacy_formula",
        "gen_legacy_derived",
        "gen_legacy_grouped_series",
        "gen_legacy_group_key",
        "gen_legacy_derived_aggregate",
        "gen_legacy_categorical_condition_on",
    }
)
HELD_KINDS = frozenset(
    {
        "faker",
        "categorical",
        "constant",
        "distribution",
        "formula",
        "derived",
        "grouped_series",
        "group_key",
        "derived_aggregate",
    }
)


@dataclass(frozen=True)
class TableColumnPlan:
    """One table's columns by route, both in declared order.

    `held` is every declined column. `kept` is every admitted column declared before the last
    held column: the columns a held function may read as siblings. An admitted column declared
    after the last held column is never read by a held one, so it is not kept.
    """

    held: tuple[dict[str, Any], ...] = ()
    kept: tuple[dict[str, Any], ...] = ()


def plan_table_columns(table: Mapping[str, Any], admission: PlanAdmission) -> TableColumnPlan:
    """Split `table`'s generate columns into held and kept; both empty when nothing is declined."""
    name = table.get("name")
    declined = {c.column for c in admission.columns if c.table == name and not c.eligible}
    columns = list(generate_columns_of(table))
    held = tuple(c for c in columns if c["name"] in declined)
    if not held:
        return TableColumnPlan()
    last = max(i for i, c in enumerate(columns) if c["name"] in declined)
    kept = tuple(c for c in columns[:last] if c["name"] not in declined)
    return TableColumnPlan(held=held, kept=kept)


def plan_needs_legacy(
    config: Mapping[str, Any],
    admission: PlanAdmission,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
) -> bool:
    """False only when every declined column is a simple held column (rules A to F).

    A plan with no declined column gives false. Every other case gives true, including a decline
    code or kind this module has never seen.
    """
    tables = [t for t in (config.get("tables") or []) if generate_columns_of(t)]
    by_key: dict[tuple[str, str], ColumnAdmission] = {
        (c.table, c.column): c for c in admission.columns
    }
    held_keys = {k for k, c in by_key.items() if not c.eligible}
    if not held_keys:
        return False
    # C: a per-parent aggregate anywhere in the plan.
    if any(is_per_parent_aggregate(c) for t in tables for c in generate_columns_of(t)):
        return True
    if not _held_columns_are_simple(tables, by_key, held_keys, provider_snapshot):
        return True
    return _held_column_is_read_elsewhere(tables, by_key, held_keys)


def _held_columns_are_simple(
    tables: list[Mapping[str, Any]],
    by_key: Mapping[tuple[str, str], ColumnAdmission],
    held_keys: set[tuple[str, str]],
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
) -> bool:
    """Rules A, B and F."""
    for table in tables:
        name = str(table["name"])
        held_here = False
        for col in generate_columns_of(table):
            key = (name, col["name"])
            if key not in held_keys:
                continue
            held_here = True
            adm = by_key[key]
            if adm.decline_code not in HELD_CODES:  # A
                return False
            kind = col.get("type")
            if kind not in HELD_KINDS:  # B
                return False
            if kind == "faker":
                faker_type = col.get("faker_type", "word")
                if not (
                    isinstance(faker_type, str) and faker_is_built_in(faker_type, provider_snapshot)
                ):
                    return False
        # F: a table that is all held has no streamed column for the table stage to run.
        if held_here and not any(
            by_key[(name, c["name"])].eligible
            for c in generate_columns_of(table)
            if (name, c["name"]) in by_key
        ):
            return False
    return True


def _held_column_is_read_elsewhere(
    tables: list[Mapping[str, Any]],
    by_key: Mapping[tuple[str, str], ColumnAdmission],
    held_keys: set[tuple[str, str]],
) -> bool:
    """Rules D and E.

    The key walk and the resolver are both needed: the resolver does not list `reference_table`
    and `reference_column`, and the key walk does not list a formula's `references`.
    """
    keys = key_column_set(tables)
    if any(k in held_keys for k in keys.reference_keys):
        return True
    for (parent, key_col), values in keys.inherit_values.items():
        if (parent, key_col) in held_keys or any((parent, v) in held_keys for v in values):
            return True
    held_tables = {t for t, _ in held_keys}
    for table in tables:
        name = str(table["name"])
        for col in generate_columns_of(table):
            consumer_held = (name, col["name"]) in held_keys
            read = sibling_input(col)
            # D: an admitted column reads a held sibling.
            if read is not None and not consumer_held and (name, read) in held_keys:
                return True
            if name in held_tables and col.get("type") == "statistical":  # E
                return True
            for edge in iter_generate_input_refs(table, col):
                if edge.phase == "post_fill" and (
                    edge.consumer_table in held_tables or edge.source_table in held_tables
                ):  # E
                    return True
                source_held = (edge.source_table, edge.source_column) in held_keys
                # D: the source is held, and the reader is not a held column of the same table.
                if source_held and not (consumer_held and edge.source_table == name):
                    return True
    return False
