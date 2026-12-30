"""The path of a missing declared column is the place where the config declares it, by list
positions, so a name with a dot or a bracket cannot make it ambiguous."""

from __future__ import annotations

import re
from typing import Any

import pytest

from decoy_engine.errors import PipelineValidationError
from decoy_engine.profile._declared_columns import DeclarationInput, check_columns_declared

_TABLE, _KEPT, _GONE = "d.x", "k.id", "gone.id"


def _col(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "redact"}


def _config(table: dict[str, Any], relationships: list[dict[str, Any]] | None = None) -> dict:
    other = {"name": "d", "columns": [_col("a"), _col("b")]}
    return {"tables": [other, {"name": _TABLE, **table}], "relationships": relationships or []}


def _at(node: Any, path: str) -> Any:
    """What `path` names in the config."""
    for name, position in re.findall(r"([^.\[\]]+)|\[(\d+)\]", path):
        node = node[name] if name else node[int(position)]
    return node


_DROP = {"op": "drop_column", "columns": [_KEPT, _GONE]}
_RELATION = {
    "parent": {"table": "d", "columns": ["a", "b"]},
    "children": [
        {"table": "other", "columns": ["a", "b"]},
        {"table": _TABLE, "columns": [_KEPT, _GONE]},
    ],
}
_CASES = {
    "column_entry": (_config({"columns": [_col(_KEPT), _col(_GONE)]}), "tables[1].columns[1]"),
    "drop_column": (
        _config(
            {
                "columns": [_col(_KEPT)],
                "transforms": [{"op": "filter", "expression": "a == 'x'"}, _DROP],
            }
        ),
        "tables[1].transforms[1].columns[1]",
    ),
    "composite_child": (
        _config({"columns": [_col(_KEPT)]}, [_RELATION]),
        "relationships[0].children[1].columns[1]",
    ),
    "first_declaration_wins": (
        _config({"columns": [_col(_KEPT), _col(_GONE)], "transforms": [_DROP]}),
        "tables[1].columns[1]",
    ),
}


@pytest.mark.parametrize(("config", "path"), _CASES.values(), ids=_CASES)
def test_the_path_of_a_missing_column_exists_in_the_config(
    config: dict[str, Any], path: str
) -> None:
    supplied = DeclarationInput(_TABLE, (_KEPT,), "descriptor", created=frozenset())
    with pytest.raises(PipelineValidationError) as refused:
        check_columns_declared(config, [supplied])
    assert refused.value.path == path
    declared = _at(config, refused.value.path)
    assert (declared["name"] if isinstance(declared, dict) else declared) == _GONE
