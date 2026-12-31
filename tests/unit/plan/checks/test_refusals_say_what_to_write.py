"""A refused declared type or fpe charset says what to write, and the example works."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import PipelineConfigError, run_config_only_checks
from decoy_engine.config import parse_pipeline_config
from decoy_engine.transforms.fpe import _CHARSETS, FPE_CHARSET_DUPLICATE_TEXT

PARSE_FORMATS = {
    "string": "{id: string/exact/v1}",
    "integer": "{id: integer/ascii/v1}",
    "decimal": "{id: decimal/plain/v1, precision: 12, scale: 2}",
    "date": "{id: date/iso8601/v1}",
}
EXAMPLES: dict[str, dict[str, Any]] = {
    "string": {"id": "string/exact/v1"},
    "integer": {"id": "integer/ascii/v1"},
    "decimal": {"id": "decimal/plain/v1", "precision": 12, "scale": 2},
    "date": {"id": "date/iso8601/v1"},
}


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


@pytest.mark.parametrize("logical", sorted(PARSE_FORMATS))
def test_a_type_without_parse_format_shows_the_one_for_the_type(logical: str) -> None:
    problem = _problem(logical_type=logical)
    assert problem.code == "declared_cast_contract_invalid"
    assert "parse_format" in problem.text and PARSE_FORMATS[logical] in problem.text


@pytest.mark.parametrize("logical", sorted(EXAMPLES))
def test_the_example_is_accepted(logical: str) -> None:
    parse_pipeline_config(_config(logical_type=logical, parse_format=EXAMPLES[logical]))


def test_a_currency_type_without_parse_format_names_the_setting() -> None:
    text = _problem(logical_type="currency").text
    assert "parse_format" in text and "currency/explicit/v1" in text


def test_a_parse_format_without_a_type_names_the_setting() -> None:
    text = _problem(parse_format={"id": "integer/ascii/v1"}).text
    assert "logical_type" in text


def test_an_unknown_format_lists_the_known_ones() -> None:
    problem = _problem(logical_type="integer", parse_format={"id": "integer/CANARY"})
    assert problem.code == "declared_cast_format_unknown"
    assert "integer/ascii/v1" in problem.text and "string/exact/v1" in problem.text
    assert "CANARY" not in problem.text


def test_an_unknown_charset_name_is_told_and_the_known_ones_are_listed() -> None:
    config = _config()
    config["tables"][0]["columns"][0] = {
        "name": "c",
        "strategy": "fpe",
        "namespace": "n",
        "provider_config": {"charset": "alphanumeric"},
    }
    with pytest.raises(Exception) as caught:
        run_config_only_checks(config)
    text = str(caught.value)
    assert "not a known name" in text
    assert all(name in FPE_CHARSET_DUPLICATE_TEXT for name in _CHARSETS)
