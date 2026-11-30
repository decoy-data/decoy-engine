"""Review round 1: four routes through `run_pipeline` where a date format or window reached the
partition in a shape the first matrix did not cover.

Each test states the main-branch result or the range code it must give.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.parity.date_range._routes import column, config, run_route, source_table
from tests.parity.date_range.test_date_range_sentinel import assert_refused, refusal

ROUTES = ["full_frame", "chunked"]
SHIFT = {"min_days": -30, "max_days": 30}


def _job(
    tmp_path: Path, cells: list[Any], provider: dict[str, Any], quarantine: Path | None = None
) -> tuple[dict[str, Any], pa.Table]:
    table = source_table(cells, pa.string())
    cfg = config(
        tmp_path, table, strategy="date_shift", provider_config=provider, quarantine=quarantine
    )
    return cfg, table


@pytest.mark.parametrize("route", ROUTES)
def test_1_a_non_iso_far_date_under_mixed_is_refused_not_quarantined(
    tmp_path: Path, route: str
) -> None:
    quarantine = tmp_path / "q.jsonl"
    cfg, table = _job(
        tmp_path, ["2024-03-05", "12/31/9999"], {**SHIFT, "date_format": "mixed"}, quarantine
    )
    assert_refused(refusal(route, cfg, table), strategy="date_shift")
    assert not quarantine.exists()


@pytest.mark.parametrize("route", ROUTES)
def test_2_declared_rows_on_two_offsets_come_out_unchanged(tmp_path: Path, route: str) -> None:
    provider = {**SHIFT, "date_format": "%Y-%m-%d %z", "preserve_values": ["2099-01-01"]}
    cells = ["2099-01-01 +0200", "2099-01-01 +0100"]
    cfg, table = _job(tmp_path, cells, provider)
    assert column(run_route(route, cfg, table)) == cells


@pytest.mark.parametrize("route", ROUTES)
def test_2_ordinary_rows_on_one_offset_beside_a_sentinel_on_another(
    tmp_path: Path, route: str
) -> None:
    provider = {**SHIFT, "date_format": "%Y-%m-%d %z", "preserve_values": ["2099-01-01"]}
    ordinary = ["2024-03-05 +0200", "2024-03-06 +0200"]
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    cfg, table = _job(tmp_path / "a", [*ordinary, "2099-01-01 +0100"], provider)
    got = column(run_route(route, cfg, table))
    ref_cfg, ref = _job(tmp_path / "b", ordinary, {**provider, "preserve_values": []})
    assert got[2] == "2099-01-01 +0100"
    assert got[:2] == column(run_route(route, ref_cfg, ref))
    assert got[:2] != ordinary


@pytest.mark.parametrize("route", ROUTES)
def test_3_an_empty_compute_range_still_keeps_sentinels_and_nulls(
    tmp_path: Path, route: str
) -> None:
    provider = {"jitter_days": 106751, "date_format": "%Y-%m-%d", "preserve_values": ["9999-12-31"]}
    cfg, table = _job(tmp_path, ["9999-12-31", None], provider)
    assert column(run_route(route, cfg, table)) == ["9999-12-31", None]


@pytest.mark.parametrize("route", ROUTES)
def test_3_an_empty_compute_range_refuses_an_ordinary_date(tmp_path: Path, route: str) -> None:
    provider = {"jitter_days": 106751, "date_format": "%Y-%m-%d", "preserve_values": ["9999-12-31"]}
    cfg, table = _job(tmp_path, ["9999-12-31", "2024-03-05"], provider)
    assert_refused(refusal(route, cfg, table), strategy="date_shift")


EDGE = "2262-04-11 23:00 -1000"
EDGE_FORMAT = "%Y-%m-%d %H:%M %z"
ZERO = {"min_days": 0, "max_days": 0, "date_format": EDGE_FORMAT}


@pytest.mark.parametrize("route", ROUTES)
def test_4_a_declared_offset_edge_date_is_returned_as_written(tmp_path: Path, route: str) -> None:
    cfg, table = _job(tmp_path, [EDGE], {**ZERO, "preserve_values": ["2262-04-11"]})
    assert column(run_route(route, cfg, table)) == [EDGE]


@pytest.mark.parametrize("route", ROUTES)
def test_4_an_undeclared_offset_edge_date_is_refused_value_free(tmp_path: Path, route: str) -> None:
    cfg, table = _job(tmp_path, [EDGE], ZERO)
    exc = refusal(route, cfg, table)
    assert_refused(exc, strategy="date_shift")
    assert "2262" not in str(exc)
