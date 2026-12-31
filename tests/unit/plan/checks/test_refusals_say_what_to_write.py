"""A refused declared type says what to write, and the example works."""

from __future__ import annotations

import re
from typing import Any

import pytest
import yaml

from decoy_engine import PipelineConfigError
from decoy_engine.config import parse_pipeline_config
from decoy_engine.contracts import declared_casting as declared
from decoy_engine.contracts.declared_casting import CURRENCY_EXAMPLE


def _config(**column: Any) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "a.csv"}},
        "tables": [{"name": "t", "columns": [{"name": "c", "strategy": "passthrough", **column}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "b.csv"}},
    }


def _problem(**column: Any) -> Any:
    with pytest.raises(PipelineConfigError) as caught:
        parse_pipeline_config(_config(**column))
    (problem,) = caught.value.problems
    return problem


TYPES = ("string", "integer", "decimal", "date", "currency")
EXAMPLE = re.compile(r"(?:logical_type: (\w+) with )?parse_format: (\{[^}]*\})")


def _example(text: str) -> dict[str, Any]:
    """The column settings that the message itself shows, read as YAML."""
    found = EXAMPLE.search(text)
    assert found, text
    logical, written = found.groups()
    settings: dict[str, Any] = {"parse_format": yaml.safe_load(written)}
    if logical:
        settings["logical_type"] = logical
    return settings


@pytest.mark.parametrize("logical", TYPES)
def test_the_example_for_a_missing_parse_format_is_accepted(logical: str) -> None:
    problem = _problem(logical_type=logical)
    assert problem.code == "declared_cast_contract_invalid"
    example = _example(problem.text)
    parse_pipeline_config(_config(logical_type=logical, **example))


@pytest.mark.parametrize(
    ("written", "logical"),
    [
        ({"id": "date/iso8601/v1"}, "date"),
        ({"id": "integer/ascii/v1"}, "integer"),
        ({"id": "string/exact/v1"}, "string"),
        ({"id": "decimal/plain/v1", "precision": 5, "scale": 2}, "decimal"),
    ],
)
def test_a_missing_type_is_taken_from_the_parse_format(
    written: dict[str, Any], logical: str
) -> None:
    text = _problem(parse_format=written).text
    assert f"logical_type: {logical}." in text
    parse_pipeline_config(_config(logical_type=logical, parse_format=written))


def test_a_column_with_neither_setting_is_given_both() -> None:
    text = _problem(error_policy="fail").text
    example = _example(text)
    assert set(example) == {"logical_type", "parse_format"}
    parse_pipeline_config(_config(error_policy="fail", **example))


@pytest.mark.parametrize(
    ("logical_type", "written"),
    [
        (None, {"id": "decimal/plain/v1", "precision": 5, "scale": 2}),
        ("decimal", {"id": "decimal/plain/v1", "precision": 5, "scale": 2}),
        (None, {**CURRENCY_EXAMPLE, "currency_code": "EUR", "precision": 6, "scale": 3}),
    ],
)
def test_the_suggested_parse_format_fits_the_output_format_that_is_there(
    logical_type: str | None, written: dict[str, Any]
) -> None:
    column: dict[str, Any] = {"output_format": written}
    if logical_type:
        column["logical_type"] = logical_type
    example = _example(_problem(**column).text)
    parse_pipeline_config(_config(**{**column, **example}))


def test_a_format_no_declared_column_takes_is_replaced() -> None:
    text = _problem(parse_format={"id": "boolean/text/v1"}).text
    assert "Replace" in text and "Add both" not in text
    parse_pipeline_config(_config(**_example(text)))


@pytest.mark.parametrize("logical_type", [None, "integer"])
def test_an_output_format_no_declared_column_takes_is_removed(logical_type: str | None) -> None:
    column: dict[str, Any] = {"output_format": {"id": "boolean/text/v1"}}
    if logical_type:
        column["logical_type"] = logical_type
    text = _problem(**column).text
    assert "Remove output_format" in text
    kept = {"logical_type": logical_type} if logical_type else {}
    parse_pipeline_config(_config(**{**kept, **_example(text)}))


def _ids(table: dict[str, set[str]]) -> set[str]:
    return set().union(*table.values())


@pytest.mark.parametrize(
    ("setting", "table"),
    [("parse_format", declared._LOGICAL_FOR), ("output_format", declared._OUTPUT_LOGICAL)],
)
def test_an_unknown_format_lists_the_ids_of_its_direction(
    setting: str, table: dict[str, set[str]]
) -> None:
    column: dict[str, Any] = {
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1"},
    }
    column[setting] = {"id": "integer/CANARY"}
    problem = _problem(**column)
    assert problem.code == "declared_cast_format_unknown"
    assert setting in problem.text and "CANARY" not in problem.text
    assert set(
        re.findall(r"[a-z0-9-]+/[a-z0-9-]+(?:/[a-z0-9-]+)?/v1|[a-z0-9-]+/v1", problem.text)
    ) == _ids(table)
