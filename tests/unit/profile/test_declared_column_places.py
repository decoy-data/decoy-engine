"""The path of a missing declared column is the place where the config declares it."""

from __future__ import annotations

import re
from typing import Any

import pytest

from decoy_engine.errors import PipelineValidationError
from decoy_engine.profile._declared_columns import DeclarationInput, check_columns_declared


def _col(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "redact"}


def _config(table: dict[str, Any], relationships: list[dict[str, Any]] | None = None) -> dict:
    other = {"name": "p", "columns": [_col("a"), _col("b")]}
    return {"tables": [other, table], "relationships": relationships or []}


def _at(node: Any, path: str) -> Any:
    """What `path` names in the config: a list is read by `[n]`, or by the name of its entry."""
    for part in re.findall(r"\[\d+\]|[^.\[\]]+", path):
        if part.startswith("["):
            node = node[int(part[1:-1])]
        elif isinstance(node, list):
            node = next(entry for entry in node if entry.get("name") == part)
        else:
            node = node[part]
    return node


_DROP = {"op": "drop_column", "columns": ["k", "gone"]}
_RELATION = {
    "parent": {"table": "p", "columns": ["a", "b"]},
    "children": [
        {"table": "other", "columns": ["a", "b"]},
        {"table": "d", "columns": ["k", "gone"]},
    ],
}
_CASES = {
    "column_entry": (
        _config({"name": "d", "columns": [_col("k"), _col("gone")]}),
        "tables.d.columns.gone",
    ),
    "drop_column": (
        _config(
            {
                "name": "d",
                "columns": [_col("k")],
                "transforms": [{"op": "filter", "expression": "k == 'x'"}, _DROP],
            }
        ),
        "tables.d.transforms[1].columns[1]",
    ),
    "composite_child": (
        _config({"name": "d", "columns": [_col("k")]}, [_RELATION]),
        "relationships[0].children[1].columns[1]",
    ),
    "first_declaration_wins": (
        _config({"name": "d", "columns": [_col("k"), _col("gone")], "transforms": [_DROP]}),
        "tables.d.columns.gone",
    ),
}


@pytest.mark.parametrize(("config", "path"), _CASES.values(), ids=_CASES)
def test_the_path_of_a_missing_column_exists_in_the_config(
    config: dict[str, Any], path: str
) -> None:
    with pytest.raises(PipelineValidationError) as refused:
        check_columns_declared(
            config, [DeclarationInput("d", ("k",), "descriptor", created=frozenset())]
        )
    assert refused.value.path == path
    declared = _at(config, refused.value.path)
    assert (declared["name"] if isinstance(declared, dict) else declared) == "gone"
