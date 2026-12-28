"""Plan check: a `joint_mask` group names its own column, real columns, and no column twice.

`joint_mask` writes every column of `provider_config.columns` from one reference row. The rule
for the list itself (`joint_mask_columns_problem`) lives with the transform, and the handler
asks it again. This check adds what needs the whole config: every listed column is declared, and
a group on a foreign key child lists no column that would stay as in the source. The values of a
foreign key child come from its parent, so its own strategy does not run and writes none of the
other columns.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.checks._relationship_child_rules import key_columns_that_can_keep_a_value
from decoy_engine.plan.checks._strategy_sites import strategy_sites
from decoy_engine.plan.column_access import config_child_keys, has_when
from decoy_engine.transforms.joint_mask import (
    joint_mask_columns_missing,
    joint_mask_columns_problem,
)

__all__ = ["check_joint_mask_groups"]

_JOINT = "joint_mask"
_NO_MASK = ("passthrough", "from_parent")


def _bad_columns(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED, expected=Expected.NON_EMPTY_LIST)
    return refusal_error(reasons.plan.JOINT_MASK_COLUMNS_INVALID, refusal)


def _nested(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.JOINT_MASK_UNSUPPORTED_IN_NESTED, refusal)


def _foreign_key_columns(config: Mapping[str, Any]) -> set[tuple[str, str]]:
    """`(table, column)` of every foreign key child of the config."""
    edges = config_child_keys(config) or ()
    return {(edge.child_table, column) for edge in edges for column in edge.child_columns}


def _masked_columns(
    table: Any,
    entries: list[Mapping[str, Any]],
    foreign_keys: set[tuple[str, str]],
    masked_keys: set[tuple[str, str]],
) -> set[Any]:
    """The columns of a table that a run masks on every row: a foreign key child whose parent key
    is masked, a column whose own strategy runs with no `when`, and the columns such a
    `joint_mask` lists."""
    masked: set[Any] = {column for child_table, column in masked_keys if child_table == table}
    for entry in entries:
        name, strategy, pc = entry.get("name"), entry.get("strategy"), entry.get("provider_config")
        if (table, name) in foreign_keys or strategy in _NO_MASK or has_when(entry):
            continue
        masked.add(name)
        if strategy == _JOINT and isinstance(pc, Mapping) and not joint_mask_columns_missing(pc):
            # A list that breaks the rule is refused at its own column.
            if joint_mask_columns_problem(pc, own=name) is None:
                masked |= set(pc["columns"])
    return masked


def check_joint_mask_groups(config: Mapping[str, Any]) -> None:
    """Refuse a `joint_mask` column whose `columns` list breaks the group rule.

    Raises:
        PlanCompileError: `plan.joint_mask_columns_invalid` or
            `plan.joint_mask_unsupported_in_nested`.
    """
    for site in strategy_sites(config):
        if site.strategy != _JOINT:
            continue
        column_at = config_root_position("tables", Name(site.table), "columns", Name(site.column))
        if site.nested:
            raise _nested(column_at)
        pc = site.config
        if not isinstance(pc, Mapping) or joint_mask_columns_missing(pc):
            continue  # a missing list keeps its own code (`joint_mask_columns_missing`)
        list_at = config_root_position(
            "tables", Name(site.table), "columns", Name(site.column), "provider_config", "columns"
        )
        if joint_mask_columns_problem(pc, own=site.column) is not None:
            raise _bad_columns(list_at)
        entries = [e for e in site.table_entry.get("columns") or () if isinstance(e, Mapping)]
        declared = {e.get("name") for e in entries}
        if any(listed not in declared for listed in pc["columns"]):
            raise _bad_columns(list_at)
        foreign_keys = _foreign_key_columns(config)
        if (site.table, site.column) in foreign_keys:
            kept = key_columns_that_can_keep_a_value(config, site.entry)
            # The group's own column keeps the code of the relationship child check.
            kept.discard((site.table, site.column))
            masked = _masked_columns(site.table, entries, foreign_keys, foreign_keys - kept)
            if any(listed not in masked for listed in pc["columns"]):
                raise _bad_columns(list_at)
