"""Plan-time rules for `email_mask` columns.

The rules read the config alone, so `decoy validate`, `compile_plan` and `run_pipeline` refuse
the same config the same way before any data is read. Each refusal has a registered code, the
registry summary as its text and a path that names the table, the column and the key.

Pattern: SQL ``FOREIGN KEY`` (a referencing column takes its values from the referenced key).
A child key takes its parent's output, so both ends of a relationship carry one rule.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
)
from decoy_engine.config import ColumnConfig
from decoy_engine.contracts.email_keep import KEEP_KEY, keep_problem, keep_value
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._strategy_sites import column_sites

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


def _refusal(at: ConfigPosition) -> Refusal:
    return config_refusal(at, Problem.NOT_ALLOWED)


def _column_at(table: Any, column: Any, key: str) -> ConfigPosition:
    return config_root_position("tables", Name(table), "columns", Name(column), Name(key))


def _columns(config: Mapping[str, Any]) -> Iterator[tuple[Any, Mapping[str, Any]]]:
    tables = config.get("tables")
    for table in tables if isinstance(tables, list) else ():
        if not isinstance(table, Mapping):
            continue
        for col in table.get("columns") or ():
            if isinstance(col, Mapping):
                yield table.get("name"), col


def _check_nested(table: Any, col: Mapping[str, Any]) -> None:
    for site in column_sites(table, col):
        if site.nested and site.strategy == _STRATEGY:
            name, column = Name(table), Name(site.column)
            at = (
                config_root_position(
                    "tables", name, "columns", column, "provider_config", "strategy"
                )
                if site.rule is None
                else config_root_position(
                    "tables",
                    name,
                    "columns",
                    column,
                    "provider_config",
                    "rules",
                    site.rule,
                    "strategy",
                )
            )
            raise refusal_error(reasons.plan.EMAIL_MASK_UNSUPPORTED_IN_NESTED, _refusal(at))


def _check_option(table: Any, column: Any, provider_config: Any) -> None:
    problem = keep_problem(provider_config)
    if problem is None:
        return
    if problem == "option_unknown":
        refusal = _refusal(_column_at(table, column, "provider_config"))
        raise refusal_error(reasons.plan.EMAIL_MASK_OPTION_UNKNOWN, refusal)
    at = _column_at(table, column, "provider_config")
    if type(provider_config) is dict:
        at = config_root_position(
            "tables", Name(table), "columns", Name(column), "provider_config", Name(KEEP_KEY)
        )
    refusal = _refusal(at)
    raise refusal_error(reasons.plan.EMAIL_MASK_KEEP_INVALID, refusal)


def _at_default(key: str, value: Any) -> bool:
    field = ColumnConfig.model_fields.get(key)
    if field is None:
        return False
    default = field.get_default(call_default_factory=True)
    return type(value) is type(default) and value == default


def _check_column(table: Any, col: Mapping[str, Any]) -> None:
    column = col.get("name")
    _check_option(table, column, col.get("provider_config"))
    for key, value in col.items():
        if key == "cardinality_mode":
            refused = value is not None and value != "reuse"
        else:
            refused = key not in _ACCEPTED_KEYS and not _at_default(key, value)
        if refused:
            refusal = _refusal(_column_at(table, column, key))
            raise refusal_error(reasons.plan.EMAIL_MASK_SETTING_UNSUPPORTED, refusal)


def _key_pairs(config: Mapping[str, Any]) -> Iterator[tuple[int, Any, _ColumnKey, _ColumnKey]]:
    """`(relationship index, orphan policy, parent column, child column)` by key position."""
    relationships = config.get("relationships")
    for index, rel in enumerate(relationships if isinstance(relationships, list) else ()):
        parent = rel.get("parent") if isinstance(rel, Mapping) else None
        if not isinstance(parent, Mapping):
            continue
        for child in rel.get("children") or ():
            if not isinstance(child, Mapping):
                continue
            pairs = zip(parent.get("columns") or (), child.get("columns") or (), strict=False)
            for parent_column, child_column in pairs:
                referenced = (str(parent.get("table")), str(parent_column))
                referencing = (str(child.get("table")), str(child_column))
                yield index, rel.get("orphan_policy"), referenced, referencing


def _same_rule(parent: Mapping[str, Any], child: Mapping[str, Any]) -> bool:
    return (
        parent.get("strategy") == child.get("strategy") == _STRATEGY
        and parent.get("namespace") == child.get("namespace")
        and keep_value(parent.get("provider_config")) == keep_value(child.get("provider_config"))
    )


def _check_relationships(config: Mapping[str, Any]) -> None:
    columns = {
        (table, col.get("name")): col
        for table, col in _columns(config)
        if isinstance(table, str) and isinstance(col.get("name"), str)
    }
    pairs = list(_key_pairs(config))
    unmasked_children: dict[_ColumnKey, set[int]] = {}
    for index, policy, _, child in pairs:
        if policy in _KEEPS_ORPHANS:
            unmasked_children.setdefault(child, set()).add(index)
    for index, policy, parent, child in pairs:
        ends = (columns.get(parent, {}), columns.get(child, {}))
        if all(end.get("strategy") != _STRATEGY for end in ends):
            continue
        # An orphan left unmasked upstream would be a parent key of this relationship.
        orphan_parent = policy in _NEEDS_MASKED_PARENT and unmasked_children.get(parent, set()) - {
            index
        }
        if not _same_rule(*ends) or orphan_parent:
            refusal = _refusal(_column_at(*child, "strategy"))
            raise refusal_error(reasons.plan.EMAIL_MASK_RELATIONSHIP_ENDS_DIFFER, refusal)


def check_email_mask(config: Mapping[str, Any]) -> None:
    """Refuse the first `email_mask` column, nested child or relationship outside the rules.

    Raises:
        PlanCompileError: with the code of the broken rule.
    """
    for table, col in _columns(config):
        _check_nested(table, col)
        if col.get("strategy") == _STRATEGY:
            _check_column(table, col)
    _check_relationships(config)
