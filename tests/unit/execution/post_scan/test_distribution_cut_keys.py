"""`post_scan.distribution` warns when a strategy that cuts values merges a mostly distinct column.

A column 90% distinct or more that comes out with fewer distinct values has likely lost a key.
`redact` removes values on purpose and is not reported. All values are made up.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.verification.postmask._column_facts import ValueFacts
from decoy_engine.verification.postmask.distribution import (
    ColumnSides,
    cuts_values,
    distribution_findings,
)
from tests.unit.execution.post_scan.test_distribution_gate import (
    SINGLE_ROUTES,
    _config,
    _rows,
    _run,
)

CUT = {"name": "code", "strategy": "truncate", "provider_config": {"length": 3}}


def _codes(distinct: int, rows: int = 100) -> list[str]:
    return [f"{40000 + i % distinct:05d}" for i in range(rows)]


def _findings(
    tmp_path: Path, values: list[str | None], column: dict[str, Any], route: str = "full_frame"
) -> list[dict[str, Any]]:
    table = pa.table({"code": pa.array(values, pa.string())})
    cfg, lazy = _config(tmp_path, table, [column])
    result = _run(tmp_path, cfg, table, lazy, route)
    return [r for r in _rows(result) if r["column"] == "code" and r["fact"] == "distinct_ratio"]


@pytest.mark.parametrize("route", SINGLE_ROUTES)
def test_a_cut_key_is_one_warning_naming_the_column_and_no_value(
    tmp_path: Path, route: str
) -> None:
    rows = _findings(tmp_path, list(_codes(100)), CUT, route)
    assert rows == [
        {
            "table": "t",
            "column": "code",
            "fact": "distinct_ratio",
            "severity": "warning",
            "delta_pct": 99.0,
        }
    ]
    assert "400" not in json.dumps(rows)


def test_ninety_percent_distinct_is_enough(tmp_path: Path) -> None:
    assert [r["severity"] for r in _findings(tmp_path, list(_codes(90)), CUT)] == ["warning"]


def test_below_ninety_percent_distinct_is_not_reported(tmp_path: Path) -> None:
    assert _findings(tmp_path, list(_codes(89)), CUT) == []


def test_nulls_do_not_count_against_the_distinct_share(tmp_path: Path) -> None:
    values = [*_codes(50, 50), *([None] * 50)]
    assert [r["severity"] for r in _findings(tmp_path, values, CUT)] == ["warning"]


def test_a_cut_that_keeps_every_value_apart_is_not_reported(tmp_path: Path) -> None:
    tail = {**CUT, "provider_config": {"length": 3, "keep": "tail"}}
    assert _findings(tmp_path, list(_codes(100)), tail) == []


def test_redact_is_not_reported(tmp_path: Path) -> None:
    assert _findings(tmp_path, list(_codes(100)), {"name": "code", "strategy": "redact"}) == []


def _sides(distinct_out: int) -> ColumnSides:
    facts = ValueFacts(100, 0, None, None)
    return ColumnSides("code", frozenset({"row_count"}), facts, facts, 100, distinct_out, cut=True)


@pytest.mark.parametrize(("distinct_out", "rows"), [(95, 0), (94, 1)])
def test_quarantined_rows_are_not_read_as_merged_values(distinct_out: int, rows: int) -> None:
    found = distribution_findings(
        "t",
        source_rows=100,
        quarantined=5,
        output_rows=95,
        columns=[_sides(distinct_out)],
        tolerance_pct=5.0,
    )
    assert len([r for r in found if r.fact == "distinct_ratio"]) == rows


@pytest.mark.parametrize(
    ("strategy", "cuts"),
    [
        ("truncate", True),
        ("bucketize", True),
        ("redact", False),
        ("hash", False),
        # Its output is a level string chosen from the whole column, not part of each cell.
        ("geo_generalize", False),
    ],
)
def test_which_strategies_cut_values(strategy: str, cuts: bool) -> None:
    assert cuts_values(strategy) is cuts
