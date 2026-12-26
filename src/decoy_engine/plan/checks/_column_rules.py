"""Column rules that strategies with a closed list of column keys share.

The rules read the config alone and return a position, or nothing. Each strategy's check raises
with its own reason code, so no function here takes or holds one.

Pattern: the check of a closed schema (JSON Schema `additionalProperties: false`): a key is
accepted by name, or it must hold its default.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
)
from decoy_engine.config import ColumnConfig
from decoy_engine.plan.checks._strategy_sites import column_sites

__all__ = [
    "column_at",
    "columns",
    "key_pairs",
    "nested_child_at",
    "refusal",
    "unsupported_setting_at",
]

_ColumnKey = tuple[str, str]


def refusal(at: ConfigPosition) -> Refusal:
    return config_refusal(at, Problem.NOT_ALLOWED)


def column_at(table: Any, column: Any, key: str) -> ConfigPosition:
    return config_root_position("tables", Name(table), "columns", Name(column), Name(key))


def columns(config: Mapping[str, Any]) -> Iterator[tuple[Any, Mapping[str, Any]]]:
    """Each `(table name, column mapping)` of the config."""
    tables = config.get("tables")
    for table in tables if isinstance(tables, list) else ():
        if not isinstance(table, Mapping):
            continue
        for col in table.get("columns") or ():
            if isinstance(col, Mapping):
                yield table.get("name"), col


def nested_child_at(table: Any, col: Mapping[str, Any], strategy: str) -> ConfigPosition | None:
    """Where the first nested child of the column that runs `strategy` names it."""
    for site in column_sites(table, col):
        if site.nested and site.strategy == strategy:
            name, column = Name(table), Name(site.column)
            if site.rule is None:
                return config_root_position(
                    "tables", name, "columns", column, "provider_config", "strategy"
                )
            return config_root_position(
                "tables",
                name,
                "columns",
                column,
                "provider_config",
                "rules",
                site.rule,
                "strategy",
            )
    return None


def _at_default(key: str, value: Any) -> bool:
    field = ColumnConfig.model_fields.get(key)
    if field is None:
        return False
    default = field.get_default(call_default_factory=True)
    return type(value) is type(default) and value == default


def unsupported_setting_at(
    table: Any, col: Mapping[str, Any], accepted_keys: frozenset[str]
) -> ConfigPosition | None:
    """Where the column holds its first setting the strategy gives no meaning to.

    That is a `cardinality_mode` other than `reuse`, or a key outside `accepted_keys` that is not
    at its model default. So a key added to the column model is refused until it is listed.
    """
    for key, value in col.items():
        if key == "cardinality_mode":
            refused = value is not None and value != "reuse"
        else:
            refused = key not in accepted_keys and not _at_default(key, value)
        if refused:
            return column_at(table, col.get("name"), key)
    return None


def key_pairs(config: Mapping[str, Any]) -> Iterator[tuple[int, Any, _ColumnKey, _ColumnKey]]:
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
