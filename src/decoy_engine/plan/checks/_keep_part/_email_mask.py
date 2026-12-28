"""Plan-time rules for `email_mask` columns.

The rules read the config alone, so `decoy validate`, `compile_plan` and `run_pipeline` refuse
the same config the same way before any data is read. Each refusal has a registered code, the
registry summary as its text and a path that names the table, the column and the key.

Pattern: SQL ``FOREIGN KEY`` (a referencing column takes its values from the referenced key).
A child key takes its parent's output, so both ends of a relationship carry one rule.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, config_root_position
from decoy_engine.contracts.keep_part.email_keep import KEEP_KEY, keep_problem, keep_value
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._column_rules import (
    column_at,
    columns,
    key_pairs,
    nested_child_at,
    refusal,
    unsupported_setting_at,
)

__all__ = ["check_email_mask"]

_STRATEGY = "email_mask"
# The column keys with a meaning here. Every other key must hold its model default, so a key
# added to the model later is refused until it is listed.
_ACCEPTED_KEYS = frozenset(
    {"name", "strategy", "namespace", "provider_config", "cardinality_mode", "deterministic"}
)
# Orphan policies that leave an orphan child key as the source wrote it, and those that do not.
_KEEPS_ORPHANS = ("preserve", "warn")
_NEEDS_MASKED_PARENT = ("remap", "fail")

_ColumnKey = tuple[str, str]


def _check_nested(table: Any, col: Mapping[str, Any]) -> None:
    at = nested_child_at(table, col, _STRATEGY)
    if at is not None:
        raise refusal_error(reasons.plan.EMAIL_MASK_UNSUPPORTED_IN_NESTED, refusal(at))


def _check_option(table: Any, column: Any, provider_config: Any) -> None:
    problem = keep_problem(provider_config)
    if problem is None:
        return
    if problem == "option_unknown":
        at = column_at(table, column, "provider_config")
        raise refusal_error(reasons.plan.EMAIL_MASK_OPTION_UNKNOWN, refusal(at))
    at = column_at(table, column, "provider_config")
    if type(provider_config) is dict:
        at = config_root_position(
            "tables", Name(table), "columns", Name(column), "provider_config", Name(KEEP_KEY)
        )
    raise refusal_error(reasons.plan.EMAIL_MASK_KEEP_INVALID, refusal(at))


def _check_column(table: Any, col: Mapping[str, Any]) -> None:
    _check_option(table, col.get("name"), col.get("provider_config"))
    at = unsupported_setting_at(table, col, _ACCEPTED_KEYS)
    if at is not None:
        raise refusal_error(reasons.plan.EMAIL_MASK_SETTING_UNSUPPORTED, refusal(at))


def _same_rule(parent: Mapping[str, Any], child: Mapping[str, Any]) -> bool:
    return (
        parent.get("strategy") == child.get("strategy") == _STRATEGY
        and parent.get("namespace") == child.get("namespace")
        and keep_value(parent.get("provider_config")) == keep_value(child.get("provider_config"))
    )


def _check_relationships(config: Mapping[str, Any]) -> None:
    by_key = {
        (table, col.get("name")): col
        for table, col in columns(config)
        if isinstance(table, str) and isinstance(col.get("name"), str)
    }
    pairs = list(key_pairs(config))
    unmasked_children: dict[_ColumnKey, set[int]] = {}
    for index, policy, _, child in pairs:
        if policy in _KEEPS_ORPHANS:
            unmasked_children.setdefault(child, set()).add(index)
    for index, policy, parent, child in pairs:
        ends = (by_key.get(parent, {}), by_key.get(child, {}))
        if all(end.get("strategy") != _STRATEGY for end in ends):
            continue
        # An orphan left unmasked upstream would be a parent key of this relationship.
        orphan_parent = policy in _NEEDS_MASKED_PARENT and unmasked_children.get(parent, set()) - {
            index
        }
        if not _same_rule(*ends) or orphan_parent:
            at = column_at(*child, "strategy")
            raise refusal_error(reasons.plan.EMAIL_MASK_RELATIONSHIP_ENDS_DIFFER, refusal(at))


def check_email_mask(config: Mapping[str, Any]) -> None:
    """Refuse the first `email_mask` column, nested child or relationship outside the rules.

    Raises:
        PlanCompileError: with the code of the broken rule.
    """
    for table, col in columns(config):
        _check_nested(table, col)
        if col.get("strategy") == _STRATEGY:
            _check_column(table, col)
    _check_relationships(config)
