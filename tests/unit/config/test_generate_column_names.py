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
    ("table", "column", "says"),
    [
        ("nope", "id", "points to unknown table 'nope'"),
        ("p", "nope", "declares no such column"),
    ],
)
def test_a_reference_to_nothing_says_where_it_stands(table: str, column: str, says: str) -> None:
    who = {"name": "who", "type": "reference", "reference_table": table, "reference_column": column}
    ((code, location, text),) = _problems(
        _config({"name": "n", "type": "sequence", "start": 1}, who, tables=(_PARENT,))
    )
    assert code == "value_error"
    assert location == "tables[1].generate_columns[1]"
    assert says in text
    assert "table 't': reference column 'who'" in text
    assert "At table" not in text  # the rule's own text names both


def test_a_key_that_spells_a_location_gets_no_names() -> None:
    config = _config({"name": "n", "type": "sequence", "start": 1})
    config["tables[0].generate_columns[0]"] = 1
    ((_, location, text),) = _problems(config)
    assert location == "tables[0].generate_columns[0]"
    assert "At table" not in text


def test_a_refused_column_has_its_names_whatever_the_text_says() -> None:
    found = _problems(_config({"name": "column 'who'", "type": "sequence", "start": 1, "x": 1}))
    ((_, _, text),) = found
    assert text.endswith(""" At table 't', column "column 'who'".""")


_PASSWORD = "made-up-pw-93"
# A secret in the query: the display policy refuses it, and the entry check lets it in.
_URL = f"postgres://db.internal:5432/app?password={_PASSWORD}"


@pytest.mark.parametrize(
    ("table", "column", "ending"),
    [
        ("t", _URL, " At table 't'."),
        (_URL, "c", " At column 'c'."),
        (_URL, _URL, None),
        ("t", "a\nb", " At table 't'."),
    ],
    ids=["column", "table", "both", "control_character"],
)
def test_a_name_that_the_name_policy_refuses_is_not_shown(
    table: str, column: str, ending: str | None
) -> None:
    config = _config({"name": column, "type": "constant"})
    config["tables"][0]["name"] = table
    with pytest.raises(PipelineConfigError) as refused:
        parse_pipeline_config(config)
    (problem,) = refused.value.problems
    assert problem.location == "tables[0].generate_columns[0].value"
    for surface in (problem.text, str(refused.value)):
        assert _PASSWORD not in surface
        assert "a\nb" not in surface
    if ending is None:
        assert " At " not in problem.text
    else:
        assert problem.text.endswith(ending)
