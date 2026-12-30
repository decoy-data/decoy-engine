"""A refusal of a generate column says which table and column, and where it stands."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import parse_pipeline_config
from decoy_engine.config import PipelineConfigError


def _config(*columns: dict[str, Any], tables: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    child = {"name": "t", "row_count": 3, "generate_columns": list(columns)}
    return {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {},
        "tables": [*tables, child],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }


def _problems(config: dict[str, Any]) -> list[tuple[str, str, str]]:
    with pytest.raises(PipelineConfigError) as refused:
        parse_pipeline_config(config)
    return [(p.code, p.location, p.text) for p in refused.value.problems]


_PARENT = {
    "name": "p",
    "row_count": 3,
    "generate_columns": [{"name": "id", "type": "sequence", "start": 1}],
}


@pytest.mark.parametrize(
    ("column", "options"),
    [
        ({"name": "who", "type": "reference"}, ["reference_table", "reference_column"]),
        ({"name": "who", "type": "formula"}, ["formula"]),
        ({"name": "who", "type": "sequence", "start": 1, "step": 0}, ["step"]),
    ],
)
def test_an_option_problem_names_its_table_and_column(
    column: dict[str, Any], options: list[str]
) -> None:
    found = _problems(_config(column))
    assert [location for _, location, _ in found] == [
        f"tables[0].generate_columns[0].{option}" for option in options
    ]
    assert all(text.endswith(" At table 't', column 'who'.") for _, _, text in found)


@pytest.mark.parametrize(
    ("table", "column", "option", "says"),
    [
        ("nope", "id", "reference_table", "points to unknown table 'nope'"),
        ("p", "nope", "reference_column", "declares no such column"),
    ],
)
def test_a_reference_to_nothing_says_where_it_stands(
    table: str, column: str, option: str, says: str
) -> None:
    who = {"name": "who", "type": "reference", "reference_table": table, "reference_column": column}
    ((code, location, text),) = _problems(
        _config({"name": "n", "type": "sequence", "start": 1}, who, tables=(_PARENT,))
    )
    assert code == "value_error"
    assert location == f"tables[1].generate_columns[1].{option}"
    assert says in text
    assert "table 't': reference column 'who'" in text
