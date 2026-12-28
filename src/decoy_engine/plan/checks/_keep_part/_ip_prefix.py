"""Plan-time rules for `ip_prefix` columns.

The rules read the config alone, so `decoy validate`, `compile_plan` and `run_pipeline` refuse
the same config the same way before any data is read. Each refusal has a registered code, the
registry summary as its text and a path that names the table, the column and the key.

An `ip_prefix` column is at no end of a relationship: a child key takes its parent's output and
runs no rule of its own, and an orphan key can be left as the source wrote it. Two columns with
one namespace and equal keep lengths write equal outputs with no relationship declared.

Pattern: the checks of `_column_rules` (a closed list of column keys).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, config_root_position
from decoy_engine.contracts.keep_part.ip_keep import keep_problem, keep_problem_key
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._column_rules import (
    column_at,
    columns,
    key_pairs,
    nested_child_at,
    refusal,
    unsupported_setting_at,
)

__all__ = ["check_ip_prefix"]

_STRATEGY = "ip_prefix"
# The column keys with a meaning here. Every other key must hold its model default, so a key
# added to the model later is refused until it is listed.
_ACCEPTED_KEYS = frozenset(
    {"name", "strategy", "namespace", "provider_config", "cardinality_mode", "deterministic"}
)


def _check_nested(table: Any, col: Mapping[str, Any]) -> None:
    at = nested_child_at(table, col, _STRATEGY)
    if at is not None:
        raise refusal_error(reasons.plan.IP_PREFIX_UNSUPPORTED_IN_NESTED, refusal(at))


def _check_option(table: Any, column: Any, provider_config: Any) -> None:
    problem = keep_problem(provider_config)
    if problem is None:
        return
    at = column_at(table, column, "provider_config")
    if problem == "option_unknown":
        raise refusal_error(reasons.plan.IP_PREFIX_OPTION_UNKNOWN, refusal(at))
    key = keep_problem_key(provider_config)
    if key is not None:
        at = config_root_position(
            "tables", Name(table), "columns", Name(column), "provider_config", Name(key)
        )
    raise refusal_error(reasons.plan.IP_PREFIX_KEEP_INVALID, refusal(at))


def _check_column(table: Any, col: Mapping[str, Any]) -> None:
    _check_option(table, col.get("name"), col.get("provider_config"))
    at = unsupported_setting_at(table, col, _ACCEPTED_KEYS)
    if at is not None:
        raise refusal_error(reasons.plan.IP_PREFIX_SETTING_UNSUPPORTED, refusal(at))


def _check_relationships(config: Mapping[str, Any]) -> None:
    masked = {
        (table, col.get("name"))
        for table, col in columns(config)
        if col.get("strategy") == _STRATEGY
        and isinstance(table, str)
        and isinstance(col.get("name"), str)
    }
    for _, _, parent, child in key_pairs(config):
        # The child's position when both ends run the strategy.
        for end in (child, parent):
            if end in masked:
                at = column_at(*end, "strategy")
                raise refusal_error(
                    reasons.plan.IP_PREFIX_RELATIONSHIP_KEY_UNSUPPORTED, refusal(at)
                )


def check_ip_prefix(config: Mapping[str, Any]) -> None:
    """Refuse the first `ip_prefix` column, nested child or relationship outside the rules.

    Raises:
        PlanCompileError: with the code of the broken rule.
    """
    for table, col in columns(config):
        _check_nested(table, col)
        if col.get("strategy") == _STRATEGY:
            _check_column(table, col)
    _check_relationships(config)
