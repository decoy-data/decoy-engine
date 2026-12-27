"""Plan checks for the `rules` form of a nested column.

Config-only, so it runs in both compile entry points. A `rules` column is not refused by the
required-settings table for a missing top-level target or strategy (`unless_present`); each rule
gets the same two refusals here, at its own path. Messages are the registry summary plus the
location: no config value.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine._nested_json import UNSET, NestedChild, effective_provider, nested_children
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.checks._generate_columns import _located
from decoy_engine.transforms.option_lists import STRATEGY_OPTION_KEYS

__all__ = ["check_nested_rules"]


# Every key of a `nested` `provider_config`, in either form.
_NESTED_KEYS = frozenset(STRATEGY_OPTION_KEYS["nested"].keys)
_RULE_KEYS = _NESTED_KEYS - {"rules", "pool_size"}
# `pool_size` belongs to the column (`resolve_pool_size`): every faker child draws from that pool.
_SINGLE_FORM_KEYS = _NESTED_KEYS - {"rules"}
# The rules form holds its children in `rules`, so no child key belongs beside the list.
_RULES_FORM_KEYS = _NESTED_KEYS - {"strategy_config", "namespace"}


def _blank(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def check_nested_rules(config: dict[str, Any]) -> None:
    """Refuse the first nested `rules` column that is malformed.

    The provider, computed-draw, `ner` and `text_mask` checks reach each rule through the strategy
    site walker, so a rule is held to what a top-level column is.

    Raises:
        PlanCompileError: the code of the first failing rule, in config order.
    """
    tables = config.get("tables")
    for table in tables if isinstance(tables, list) else []:
        if not isinstance(table, dict):
            continue
        for col in table.get("columns") or []:
            if not isinstance(col, dict) or col.get("strategy") != "nested":
                continue
            pc = col.get("provider_config")
            if not isinstance(pc, dict):
                continue
            where = f"tables.{table.get('name', '?')}.columns.{col.get('name', '?')}"
            label = f"table {table.get('name', '?')!r}, column {col.get('name', '?')!r}"
            if "rules" not in pc:
                _check_single_form(where, label, pc, col.get("provider"))
                continue
            _check_column(where, label, pc, column_provider=col.get("provider"))


def _refuse(code: Any, path: str, label: str, index: int | None = None) -> PlanCompileError:
    at = label if index is None else f"{label}, rule {index}"
    return _located(str(code), path, at)


def _check_written_namespace(
    where: str, label: str, config: Any, child: NestedChild, index: int | None
) -> None:
    """Refuse a child namespace that is written but is not a non-blank string.

    Key presence on the child's own config mapping decides whether it was written, so an absent
    key is allowed and an explicit null, blank, whitespace or non-string value is refused. The
    value is read through `nested_children`, the same reader the run uses."""
    if isinstance(config, dict) and "namespace" in config and _blank(child.namespace):
        raise _refuse(
            reasons.plan.NESTED_RULE_NAMESPACE_INVALID,
            f"{where}.{child.config_path}.namespace",
            label,
            index,
        )


def _check_keys(where: str, label: str, pc: dict[str, Any], allowed: frozenset[str]) -> None:
    """Refuse a key outside `allowed`. The path stops at the mapping: a key is config text."""
    if any(key not in allowed for key in pc):
        raise _refuse(reasons.plan.NESTED_KEY_UNKNOWN, f"{where}.provider_config", label)


def _check_single_form(where: str, label: str, pc: dict[str, Any], column_provider: Any) -> None:
    _check_keys(where, label, pc, _SINGLE_FORM_KEYS)
    [child] = nested_children(pc)
    _check_written_namespace(where, label, pc, child, None)
    if child.strategy == "faker":
        _check_single_form_provider(where, label, child, column_provider)


def _check_single_form_provider(
    where: str, label: str, child: NestedChild, column_provider: Any
) -> None:
    """A single-form faker child takes its provider from `strategy_config` or the column: one of
    the two, or the same name in both."""
    path = f"{where}.{child.config_path}.strategy_config.provider"
    if child.provider is not UNSET:
        if _blank(child.provider):
            raise _refuse(reasons.plan.NESTED_RULE_PROVIDER_INVALID, path, label)
        if column_provider and column_provider != child.provider:
            raise _refuse(reasons.plan.NESTED_PROVIDER_DIFFERS, path, label)
    if not effective_provider(child, column_provider):
        raise _refuse(reasons.plan.FAKER_REQUIRES_PROVIDER, path, label)


def _check_column(where: str, label: str, pc: dict[str, Any], *, column_provider: Any) -> None:
    rules = pc["rules"]
    _check_keys(where, label, pc, _RULES_FORM_KEYS)
    if "target" in pc or "strategy" in pc:
        raise _refuse(
            reasons.plan.NESTED_RULES_AND_TARGET_BOTH_SET, f"{where}.provider_config.rules", label
        )
    if not isinstance(rules, list) or not rules:
        raise _refuse(reasons.plan.NESTED_RULES_EMPTY, f"{where}.provider_config.rules", label)
    seen_targets: set[str] = set()
    code_set_seen = False
    for child, rule in zip(nested_children(pc), rules, strict=True):
        at = f"{where}.{child.config_path}"
        i = child.index
        for key in rule if isinstance(rule, dict) else ():
            if key not in _RULE_KEYS:
                raise _refuse(reasons.plan.NESTED_RULE_KEY_UNKNOWN, at, label, i)
        _check_written_namespace(where, label, rule, child, i)
        if _blank(child.target):
            raise _refuse(reasons.plan.NESTED_TARGET_UNSET, f"{at}.target", label, i)
        if _blank(child.strategy):
            raise _refuse(reasons.plan.NESTED_STRATEGY_UNSET, f"{at}.strategy", label, i)
        if child.provider is not UNSET and _blank(child.provider):
            raise _refuse(
                reasons.plan.NESTED_RULE_PROVIDER_INVALID,
                f"{at}.strategy_config.provider",
                label,
                i,
            )
        # A faker rule needs a provider; whether it is known and poolable is checked after.
        if child.strategy == "faker" and effective_provider(child, column_provider) is None:
            raise _refuse(
                reasons.plan.NESTED_RULE_FAKER_PROVIDER_MISSING,
                f"{at}.strategy_config.provider",
                label,
                i,
            )
        if child.target in seen_targets:
            raise _refuse(reasons.plan.NESTED_RULE_TARGET_DUPLICATE, f"{at}.target", label, i)
        seen_targets.add(child.target)
        if child.strategy == "code_set":
            if code_set_seen:
                raise _refuse(
                    reasons.plan.NESTED_RULES_CODE_SET_REPEATED, f"{at}.strategy", label, i
                )
            code_set_seen = True
