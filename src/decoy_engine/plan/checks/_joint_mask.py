"""Plan check: a `joint_mask` group names its own column, real columns, and no column twice.

`joint_mask` writes every column of `provider_config.columns` from one reference row. The rule
for the list itself (`joint_mask_columns_problem`) lives with the transform, and the handler
asks it again. This check adds what needs the whole config: every listed column is declared, and
a foreign key child lists no other column. The values of a foreign key child come from its parent,
so its own strategy does not run and would write none of the other columns.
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
from decoy_engine.plan.checks._strategy_sites import strategy_sites
from decoy_engine.transforms.joint_mask import joint_mask_columns_problem

__all__ = ["check_joint_mask_groups"]

_JOINT = "joint_mask"


def _bad_columns(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED, expected=Expected.NON_EMPTY_LIST)
    return refusal_error(reasons.plan.JOINT_MASK_COLUMNS_INVALID, refusal)


def _nested(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.NOT_ALLOWED)
    return refusal_error(reasons.plan.JOINT_MASK_UNSUPPORTED_IN_NESTED, refusal)


def _foreign_key_columns(config: Mapping[str, Any]) -> set[tuple[str, str]]:
    """`(table, column)` of every foreign key child of the config."""
    return {
        (child["table"], column)
        for relationship in config.get("relationships") or ()
        for child in relationship.get("children") or ()
        for column in child.get("columns") or ()
        if isinstance(child.get("table"), str) and isinstance(column, str)
    }


def check_joint_mask_groups(config: Mapping[str, Any]) -> None:
    """Refuse a `joint_mask` column whose `columns` list breaks the group rule.

    Raises:
        PlanCompileError: `plan.joint_mask_columns_invalid` or
            `plan.joint_mask_unsupported_in_nested`.
    """
    foreign_keys = _foreign_key_columns(config)
    for site in strategy_sites(config):
        if site.strategy != _JOINT:
            continue
        column_at = config_root_position("tables", Name(site.table), "columns", Name(site.column))
        if site.nested:
            raise _nested(column_at)
        pc = site.config
        if not isinstance(pc, Mapping) or not pc.get("columns"):
            continue  # a missing list keeps its own code (`joint_mask_columns_missing`)
        list_at = config_root_position(
            "tables", Name(site.table), "columns", Name(site.column), "provider_config", "columns"
        )
        if joint_mask_columns_problem(pc, own=site.column) is not None:
            raise _bad_columns(list_at)
        declared = {
            e.get("name") for e in site.table_entry.get("columns") or () if isinstance(e, Mapping)
        }
        if any(listed not in declared for listed in pc["columns"]):
            raise _bad_columns(list_at)
        if (site.table, site.column) in foreign_keys and len(pc["columns"]) > 1:
            raise _bad_columns(list_at)
