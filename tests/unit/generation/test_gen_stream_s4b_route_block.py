"""GEN-STREAM-ALL S4b: the run record carries the generation route and its coded declines.

A9: a run of a plan with one `derived` column puts
`quality_metrics["generation_route"]` on the result, with the table, column and registered code of
the decline and nothing else. A11: the reader model refuses a free-text `route` and a bool `code`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import ParquetTransactionalSink, run_pipeline
from decoy_engine.generation._plan_entry import generate_tables_streamed
from decoy_engine.generation.stream._route_report import read_generation_route
from tests.unit.generation.relational._support import plan_of
from tests.unit.generation.unique._gu_e2_support import cfg, table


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
DERIVED_ONLY = {"name": "f", "type": "formula", "formula": "1"}


def _run(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return run_pipeline(_config(columns), engine_version="gsa-s4b").quality_metrics


def test_a_derived_column_reports_the_held_column_and_its_code() -> None:
    block = _run([ID, DERIVED])["generation_route"]
    assert block == {
        "route": "resident",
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
    assert read.route == "resident"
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


def test_a_streamed_run_reports_the_streamed_route_without_declines(tmp_path: Path) -> None:
    plan = plan_of(cfg([table("t", 50, [ID])]))
    result = generate_tables_streamed(
        plan, sink=ParquetTransactionalSink(tmp_path / "out"), budget_bytes=256 * 1024 * 1024
    )
    assert result.mode == "streamed"
    assert result.route.as_block() == {"route": "streamed", "declines": []}
    assert read_generation_route(result.route.as_block()).route == "streamed"


def test_a_legacy_result_reports_its_declines_through_the_same_property() -> None:
    # A table with only a declined column keeps the whole-table route.
    plan = plan_of(cfg([table("t", 5, [DERIVED_ONLY])]))
    result = generate_tables_streamed(plan, sink=None)
    assert result.route.as_block() == {
        "route": "legacy",
        "declines": [{"table": "t", "column": "f", "code": "gen_legacy_formula"}],
    }


def test_the_reader_error_does_not_echo_a_rejected_value() -> None:
    sentinel = "SENTINEL-4f1c9e"
    for block in (
        {"route": sentinel, "declines": []},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "code": sentinel}]},
        {"route": "legacy", "declines": [{**GOOD_DECLINE, "table": 7, "column": sentinel}]},
    ):
        with pytest.raises(ValidationError) as caught:
            read_generation_route(block)
        assert sentinel not in str(caught.value)


@pytest.mark.parametrize(
    "block",
    [
        {"route": "legacy", "declines": []},
    ],
)
def test_the_reader_refuses_a_route_that_contradicts_its_declines(block: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        read_generation_route(block)


@pytest.mark.parametrize("route", ["streamed", "resident"])
def test_the_reader_accepts_a_core_route_that_lists_held_columns(route: str) -> None:
    assert read_generation_route({"route": route, "declines": [GOOD_DECLINE]}).route == route
