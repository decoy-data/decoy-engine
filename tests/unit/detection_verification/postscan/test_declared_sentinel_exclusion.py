"""DATE-RANGE-SENTINEL S6: declared sentinel rows are left out of the residual-PII identity count.

A column that declares `preserve_values` keeps those rows unmasked on purpose. The post-mask
check must not read them as a mask that did not fire, and must not hide a real leak on any other
row. The report shows, per column, how many rows the declaration kept (`declared_sentinel_rows`).
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.verification.postmask import from_table, run_post_mask, run_post_mask_tables

LIMIT = "512MB"
SENTINEL = "9999-12-31"
OTHER = "1900-01-01"
BOTH = [SENTINEL, OTHER]
ROUTES = ("frames", "tables")


def _config(
    strategy: str = "date_shift", provider_config: dict[str, Any] | None = None, **column: Any
) -> dict[str, Any]:
    pc = {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d", "preserve_values": BOTH}
    entry = {"name": "dob", "strategy": strategy, "provider_config": provider_config or pc}
    return {"version": 2, "tables": [{"name": "t", "columns": [{**entry, **column}]}]}


def _run(route: str, source: pa.Array, output: pa.Array, config: dict[str, Any], tmp: Path):
    src, out = pa.table({"dob": source}), pa.table({"dob": output})
    if route == "frames":
        return run_post_mask({"t": src.to_pandas()}, {"t": out.to_pandas()}, config=config)
    return run_post_mask_tables(
        {"t": from_table("t", src)},
        {"t": from_table("t", out)},
        config=config,
        keys=(),
        scratch=tmp,
        memory_limit=LIMIT,
    )


def _dob(report: dict[str, Any]) -> dict[str, Any]:
    rows = [f for f in report["residual_pii"] if f["column"] == "dob"]
    assert len(rows) == 1, rows
    return rows[0]


@pytest.mark.parametrize("route", ROUTES)
def test_at_p1_all_sentinel_rows_do_not_grade_fail(route: str, tmp_path: Path) -> None:
    values = pa.array([SENTINEL, OTHER] * 50)
    row = _dob(_run(route, values, values, _config(), tmp_path))
    assert row["severity"] != "fail", row["message"]
    assert row["source_compared"] is False


@pytest.mark.parametrize("route", ROUTES)
def test_at_p2_real_unchanged_rows_still_fail(route: str, tmp_path: Path) -> None:
    values = pa.array([SENTINEL, OTHER] * 48 + ["1980-05-17", "1981-06-18", "1982-07-19", SENTINEL])
    row = _dob(_run(route, values, values, _config(), tmp_path))
    assert row["severity"] == "fail"
    assert row["source_identity_rate"] == 1.0
    assert row["declared_sentinel_rows"] == 97


@pytest.mark.parametrize("route", ROUTES)
def test_at_p4_report_counts_the_excluded_rows_and_says_so(route: str, tmp_path: Path) -> None:
    values = pa.array([SENTINEL, OTHER] * 3 + [SENTINEL] + ["1980-05-17"] * 3)
    shifted = pa.array([SENTINEL, OTHER] * 3 + [SENTINEL] + ["1980-06-01"] * 3)
    row = _dob(_run(route, values, shifted, _config(), tmp_path))
    assert row["declared_sentinel_rows"] == 7
    assert "7" in row["message"]
    assert "declared sentinel" in row["message"]


@pytest.mark.parametrize("route", ROUTES)
def test_at_p4_no_declaration_means_no_field(route: str, tmp_path: Path) -> None:
    values = pa.array(["1980-05-17"] * 10)
    config = _config(provider_config={"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d"})
    row = _dob(_run(route, values, values, config, tmp_path))
    assert "declared_sentinel_rows" not in row


@pytest.mark.parametrize("route", ROUTES)
def test_a_gated_column_gets_no_exclusion(route: str, tmp_path: Path) -> None:
    """A `when` gate leaves rows unmasked that are not sentinels by declaration: never excluded."""
    values = pa.array([SENTINEL, OTHER] * 50)
    row = _dob(_run(route, values, values, _config(when="1 == 1"), tmp_path))
    assert "declared_sentinel_rows" not in row
    assert row["severity"] == "fail"


def test_at_p3_far_dates_in_date32_and_timestamp_are_read(tmp_path: Path) -> None:
    far = dt.date(9999, 12, 31)
    far_ts = dt.datetime(9999, 12, 31, 12, 0, 0)
    for source in (
        pa.array([far] * 5 + [dt.date(1980, 5, 17)], pa.date32()),
        pa.array([far_ts] * 5 + [dt.datetime(1980, 5, 17)], pa.timestamp("us")),
    ):
        report = _run("tables", source, source, _config(), tmp_path)
        assert report["pass_failed_with"] is None
        rows = [
            f for f in report["residual_pii"] if f["column"] == "dob" and f["severity"] == "error"
        ]
        assert rows == []


def test_a_typed_date_column_excludes_its_sentinel_rows(tmp_path: Path) -> None:
    far = dt.date(9999, 12, 31)
    source = pa.array([far, dt.date(1900, 1, 1)] * 10, pa.date32())
    report = _run(
        "tables", source, source, _config(provider_config={"preserve_values": BOTH}), tmp_path
    )
    assert pd.notna(report["generated_at"])
    for f in report["residual_pii"]:
        if f["column"] == "dob":
            assert f["declared_sentinel_rows"] == 20
            assert f["severity"] != "fail"
