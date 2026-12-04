"""GEN-STREAM-ALL S4b: the run record carries the generation route and its coded declines.

A9: a run of a plan with one `derived` column puts
`quality_metrics["generation_route"]` on the result, with the table, column and registered code of
the decline and nothing else. A11: the reader model refuses a free-text `route` and a bool `code`.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.generation.stream._route_report import read_generation_route


def _config(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {},
            "tables": [{"name": "t", "row_count": 5, "generate_columns": columns}],
            "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
        }
    ).model_dump()


ID = {"name": "id", "type": "sequence", "start": 1, "step": 1}
DERIVED = {"name": "c", "type": "derived", "expression": "id * 2"}


def _run(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return run_pipeline(_config(columns), engine_version="gsa-s4b").quality_metrics


def test_a_derived_column_reports_the_legacy_route_and_its_code() -> None:
    block = _run([ID, DERIVED])["generation_route"]
    assert block == {
        "route": "legacy",
        "declines": [{"table": "t", "column": "c", "code": "gen_legacy_derived"}],
    }
    assert ("route", block["declines"][0]["code"]) in reasons.REASONS


def test_the_block_carries_no_summary_text_or_value() -> None:
    block = _run([ID, DERIVED])["generation_route"]
    summary = reasons.get("route", "gen_legacy_derived").summary
    assert set(block) == {"route", "declines"}
    assert set(block["declines"][0]) == {"table", "column", "code"}
    assert summary not in repr(block)


def test_an_eligible_plan_reports_a_resident_route_without_declines() -> None:
    block = _run([ID])["generation_route"]
    assert block == {"route": "resident", "declines": []}


def test_the_reader_accepts_what_the_run_wrote() -> None:
    block = _run([ID, DERIVED])["generation_route"]
    read = read_generation_route(block)
    assert read.route == "legacy"
    assert [(d.table, d.column, d.code) for d in read.declines] == [
        ("t", "c", "gen_legacy_derived")
    ]


GOOD_DECLINE = {"table": "t", "column": "c", "code": "gen_legacy_derived"}


@pytest.mark.parametrize(
    "block",
    [
        {"route": "legacy: the column is derived", "declines": []},
        {"route": "pandas", "declines": []},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "code": True}]},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "code": "a derived column, row by row"}]},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "code": "gen_legacy_no_such_code"}]},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "code": "runtime_error"}]},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "value": "x"}]},
        {"route": "legacy"},
    ],
)
def test_the_reader_refuses_free_text_and_unregistered_codes(block: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        read_generation_route(block)
