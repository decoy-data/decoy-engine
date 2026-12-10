"""Plan-time check for `nested` columns: the target must be inside the one JSONPath subset.

The handler reads the target with the same `parse_target`, so a config that compiles here is a
config the run accepts. `decoy validate` (`run_config_only_checks`) and `decoy run`
(`compile_plan`) both call this. The message names the table, column, position and form, and shows
the target text (config, not data) up to a fixed length. It never holds a cell value.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine._nested_json import TargetRefusal, nested_children, parse_target
from decoy_engine.plan.checks._code_set_locator import check_code_set_corpus_locators
from decoy_engine.plan.checks._generate_columns import _located
from decoy_engine.plan.checks._nested_rules import check_nested_rules

__all__ = ["check_nested_columns", "check_nested_targets"]

_SHOWN = 64


def check_nested_columns(config: dict[str, Any]) -> None:
    """The nested checks that run before any consumer that reads a nested child's strategy.

    The code_set credential check stays first. Each rule's field types are checked next, so a
    malformed rule is refused by code and path before a shape lookup reads its strategy.
    """
    check_code_set_corpus_locators(config)
    check_nested_rules(config)
    check_nested_targets(config)


def check_nested_targets(config: dict[str, Any]) -> None:
    """Refuse a `nested` column whose `target` is outside the supported JSONPath subset."""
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
            for child in nested_children(pc):
                # An unset or non-string target keeps its own refusal (nested_target_unset).
                if not isinstance(child.target, str) or not child.target:
                    continue
                found = parse_target(child.target)
                if isinstance(found, TargetRefusal):
                    table_name, col_name = table.get("name", "?"), col.get("name", "?")
                    raise _located(
                        str(reasons.plan.NESTED_TARGET_UNSUPPORTED),
                        f"tables.{table_name}.columns.{col_name}.{child.config_path}.target",
                        where=(
                            f"table {table_name!r}, column {col_name!r}: {found.form} at "
                            f"position {found.position}, {_shown(child.target)}"
                        ),
                    )


def _shown(target: str) -> str:
    if len(target) <= _SHOWN:
        return f"target {target!r}"
    return f"target (first {_SHOWN} of {len(target)} characters): {target[:_SHOWN]!r}"
