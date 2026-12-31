"""No config refusal repeats a table, column or reference name that the name policy refuses.

A connection string typed where a name belongs can hold a password. The place stays in the
refusal; an ordinary name is shown as before.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_core import ValidationError

from decoy_engine import parse_pipeline_config
from decoy_engine.config import PipelineConfig, PipelineConfigError, override_sources
from decoy_engine.errors import PipelineValidationError
from decoy_engine.profile._declared_columns import (
    DeclarationInput,
    check_columns_declared,
    declaration_findings,
)
from decoy_engine.profile._scan_declaration import scan_declaration
from decoy_engine.safe_output import validation_problems

PASSWORD = "made-up-pw-93"
# A secret in the query: the display policy refuses it, and the entry check lets it in.
URL = f"postgres://db.internal:5432/app?password={PASSWORD}"


def _generate(table: str, *columns: dict[str, Any]) -> dict[str, Any]:
    return {"name": table, "row_count": 3, "generate_columns": list(columns)}


def _config(*tables: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {},
        "tables": list(tables),
        "targets": {
            t["name"]: {"type": "file", "format": "csv", "path": "o.csv"}
            for t in tables
            if isinstance(t.get("name"), str)
        },
        **extra,
    }


def _refused(config: dict[str, Any]) -> PipelineConfigError:
    with pytest.raises(PipelineConfigError) as refused:
        parse_pipeline_config(config)
    return refused.value


def _surfaces(error: PipelineConfigError) -> list[str]:
    return [str(error), *(f"{p.location} {p.text}" for p in error.problems)]


_ID = {"name": "id", "type": "sequence", "start": 1}


def _reference(table: str, column: str) -> dict[str, Any]:
    return {
        "name": "who",
        "type": "reference",
        "reference_table": table,
        "reference_column": column,
    }


_MASK = {"name": URL, "columns": [{"name": "id", "strategy": "redact"}]}
_SOURCE = {"type": "file", "format": "csv", "path": "a.csv", "has_header": True}
_CASES = {
    "unknown_table": _config(_generate("t", _reference(URL, "id"))),
    "unknown_column": _config(_generate("p", _ID), _generate("t", _reference("p", URL))),
    "mask_kind_parent": {
        **_config(_MASK, _generate("t", _reference(URL, "id"))),
        "sources": {URL: _SOURCE},
    },
    # The rule writes this table name outside quotes, before the column.
    "parent_named_bare": _config(_generate(URL, _ID), _generate("t", _reference(URL, "nope"))),
    "duplicate_column": _config(_generate("t", {**_ID, "name": URL}, {**_ID, "name": URL})),
    "mixed_table": _config(
        {**_generate(URL, _ID), "columns": [{"name": "id", "strategy": "redact"}]}
    ),
    "source_key_in_the_location": {
        **_config(_MASK),
        "sources": {URL: {k: v for k, v in _SOURCE.items() if k != "path"}},
    },
}


@pytest.mark.parametrize("config", _CASES.values(), ids=_CASES)
def test_a_refused_name_is_on_no_surface(config: dict[str, Any]) -> None:
    error = _refused(config)
    assert error.problems
    for surface in _surfaces(error):
        assert PASSWORD not in surface


def test_the_refusal_keeps_the_place_and_says_what_it_said() -> None:
    (problem,) = _refused(_CASES["unknown_table"]).problems
    assert problem.location == "tables[0].generate_columns[0]"
    assert problem.text == "table 't': reference column 'who' points to unknown table <name>"


def test_an_ordinary_name_is_shown_as_before() -> None:
    (problem,) = _refused(_config(_generate("t", _reference("nope", "id")))).problems
    assert problem.text == "table 't': reference column 'who' points to unknown table 'nope'"


def test_a_declaration_refusal_names_no_refused_column_or_table() -> None:
    columns = [{"name": "id", "strategy": "redact"}, {"name": URL, "strategy": "redact"}]
    config = {"tables": [{"name": "t", "columns": columns}]}
    supplied = DeclarationInput("t", ("id",), "descriptor", created=frozenset())
    with pytest.raises(PipelineValidationError) as refused:
        check_columns_declared(config, [supplied])
    (finding,) = declaration_findings(config, [supplied])
    for surface in (str(refused.value), finding.detail, str(refused.value.path)):
        assert PASSWORD not in surface
    assert "column <name> is declared" in str(refused.value)
    assert refused.value.path == "tables[0].columns[1]"

    with pytest.raises(PipelineValidationError) as unknown:
        check_columns_declared(config, [DeclarationInput(URL, ("id",), "t")])
    assert PASSWORD not in str(unknown.value)
    assert "source <name> has no tables entry" in str(unknown.value)


def test_a_source_override_names_no_refused_table() -> None:
    with pytest.raises(PipelineConfigError) as refused:
        override_sources({"tables": [{"name": URL}]}, sources={"other": _SOURCE})
    assert PASSWORD not in str(refused.value)
    assert "['other']" in str(refused.value)


@pytest.mark.parametrize(
    "config",
    [{"sources": {URL: 1}}, {"sources": {"t": _SOURCE}, URL: 1}],
    ids=["source_name", "top_level_key"],
)
def test_a_scan_config_refusal_names_no_refused_key(config: dict[str, Any]) -> None:
    with pytest.raises(PipelineConfigError) as refused:
        scan_declaration(config, None)
    assert PASSWORD not in str(refused.value)


@pytest.mark.parametrize(
    ("sources", "location"),
    [
        ({URL: {k: v for k, v in _SOURCE.items() if k != "path"}}, "sources"),
        ({"t": {k: v for k, v in _SOURCE.items() if k != "path"}}, "sources.t.file.path"),
        ({"<name>": {k: v for k, v in _SOURCE.items() if k != "path"}}, "sources.<name>.file.path"),
    ],
    ids=["refused_key", "ordinary_key", "a_key_that_reads_like_the_placeholder"],
)
def test_the_location_stops_at_a_key_that_the_policy_refuses(
    sources: dict[str, Any], location: str
) -> None:
    (name,) = sources
    config = {**_config({"name": name, "columns": [{"name": "id", "strategy": "redact"}]})}
    found = [p.location for p in _refused({**config, "sources": sources}).problems]
    assert location in found


def test_the_converter_is_safe_without_the_raw_config() -> None:
    with pytest.raises(ValidationError) as refused:
        PipelineConfig.model_validate(_CASES["unknown_table"])
    for problem in validation_problems(refused.value):
        assert PASSWORD not in f"{problem.location} {problem.text}"


def test_a_name_given_as_bytes_is_rendered_from_what_was_validated() -> None:
    table = {"name": URL.encode(), "generate_columns": [_ID]}
    for surface in _surfaces(_refused(_config(table))):
        assert PASSWORD not in surface


def test_a_parent_named_by_a_slash_is_not_shown_bare() -> None:
    (problem,) = _refused(
        _config(_generate("/", _ID), _generate("t", _reference("/", "nope")))
    ).problems
    assert "points to <name>.'nope', but <name> declares no such column" in problem.text


def test_advice_is_not_changed_by_a_value_elsewhere_in_the_config() -> None:
    masked = {"name": "m", "columns": [{"name": "id", "strategy": "redact"}]}
    config = {
        **_config(masked),
        "sources": {"m": {**_SOURCE, "path": "fraction/count"}},
        "subset": {"seeds": [{"table": "m", "mode": "sample", "key_columns": ["id"]}]},
    }
    (problem,) = _refused(config).problems
    assert problem.text == (
        "subset seed for table 'm': mode='sample' requires exactly one of fraction/count"
    )
