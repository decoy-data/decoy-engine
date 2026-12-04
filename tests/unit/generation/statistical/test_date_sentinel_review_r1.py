"""DATE-RANGE-SENTINEL S7 review round 1: six gaps found by the first code gate."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.generation._window_admission import (
    GenerationAdmissionError,
    classify_window_table,
)
from decoy_engine.generation.statistical import StatisticalSpecError, load_spec
from decoy_engine.generation.statistical._datetime_bounds import BoundProblem, bound_problem
from decoy_engine.generators.columns import ColumnGenerator
from decoy_engine.profiling._snapshot_values import distribution_snapshot_document
from decoy_engine.quality.snapshot import compute_distribution_snapshot

FAR = date(9999, 12, 31)
FAR_TEXT = "9999-12-31"
UNBOUNDED = reasons.plan.GENERATION_UNBOUNDED_COLUMN


def _fit(cells: list[Any], declared: list[str] | None = None) -> dict[str, Any]:
    frame = pd.DataFrame({"end": pd.Series(cells, dtype=object)})
    kwargs: dict[str, Any] = {}
    if declared is not None:
        kwargs["preserve_values_by_column"] = {"end": declared}
    return distribution_snapshot_document(frame, include_values=True, **kwargs)


def _ordinary(start: date, count: int) -> list[date]:
    return [date.fromordinal(start.toordinal() + i * 3) for i in range(count)]


def _cfg(doc: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "name": "end",
        "type": "distribution",
        "snapshot_document": doc,
        "source_column": "end",
        "preserve_values": [FAR_TEXT],
        **extra,
    }


# 1. a zoned source timestamp is matched on the day the source wrote
def test_r1_a_zoned_timestamp_matches_its_declared_day_before_the_utc_shift() -> None:
    cells = pd.Series(pd.to_datetime(["2020-01-01 00:30"] * 3 + ["2020-03-05 12:00"] * 3))
    frame = pd.DataFrame({"d": cells.dt.tz_localize("Asia/Tokyo")})
    snap = compute_distribution_snapshot(frame, preserve_values_by_column={"d": ["2020-01-01"]})
    col = snap["columns"]["d"]
    assert col["stats"]["sentinels"] == [{"start_year": 2020, "end_year": 2020, "count": 3}] or (
        col["stats"]["sentinels"][0]["count"] == 3
    )
    assert col["stats"]["min"].startswith("2020-03-05")


# 2. the fitted null rate applies when no override is set
def test_r1_the_distribution_generator_applies_the_fitted_null_rate() -> None:
    doc = _fit([None] * 50 + [FAR] * 50, [FAR_TEXT])
    out = ColumnGenerator(seed=3).generate_column(400, _cfg(doc), "t", {})
    nulls = int(out.isna().sum())
    assert 120 <= nulls <= 280, nulls


def test_r1_a_null_probability_override_owns_the_nulls() -> None:
    doc = _fit([None] * 50 + [FAR] * 50, [FAR_TEXT])
    out = ColumnGenerator(seed=3).generate_column(200, _cfg(doc, null_probability=0.0), "t", {})
    assert int(out.isna().sum()) == 0


# 3. a bare v1 datetime snapshot cannot honor a declaration
def test_r1_a_bare_datetime_snapshot_with_a_declaration_is_refused() -> None:
    snap = compute_distribution_snapshot(pd.DataFrame({"end": pd.to_datetime(["2020-01-01"] * 5)}))
    cfg = {
        "name": "end",
        "type": "distribution",
        "snapshot": snap["columns"]["end"],
        "preserve_values": [FAR_TEXT],
    }
    with pytest.raises(StatisticalSpecError) as caught:
        ColumnGenerator(seed=3).generate_column(5, cfg, "t", {})
    assert caught.value.code == reasons.plan.STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH
    assert "9999" not in str(caught.value)


# 4. window admission checks the shift only for live sentinels the derived column shifts
def _window_cfg(derived: dict[str, Any]) -> dict[str, Any]:
    start = {"name": "start", "type": "statistical"}
    return {"tables": [{"name": "t", "row_count": 10, "generate_columns": [start, derived]}]}


def _spec(cells: list[Any], declared: list[str]) -> Any:
    doc = _fit(cells, declared)
    return load_spec(
        {
            "name": "start",
            "type": "statistical",
            "preserve_values": declared,
            "source_column": "end",
        },
        snapshot=doc,
    )


def test_r1_a_zero_count_far_declaration_does_not_block_a_window() -> None:
    spec = _spec(_ordinary(date(2020, 1, 1), 60), [FAR_TEXT])
    derived = {
        "name": "end",
        "type": "windowed_date",
        "anchor": "start",
        "min_days": 1,
        "max_days": 9,
    }
    classify_window_table(_window_cfg(derived), "t", statistical_specs={("t", "start"): spec})


def test_r1_a_live_sentinel_shifted_past_the_bounds_is_refused_at_admission() -> None:
    spec = _spec(_ordinary(date(2020, 1, 1), 60) + [date(2200, 12, 30)] * 40, ["2200-12-30"])
    derived = {
        "name": "end",
        "type": "windowed_date",
        "anchor": "start",
        "min_days": 1,
        "max_days": 30,
    }
    with pytest.raises(GenerationAdmissionError) as caught:
        classify_window_table(_window_cfg(derived), "t", statistical_specs={("t", "start"): spec})
    assert caught.value.code == UNBOUNDED


# 5. redaction keeps the far-year flag before folding
def test_r1_a_redacted_fit_keeps_a_far_undeclared_year_visible_to_window_admission() -> None:
    cells = _ordinary(date(2020, 1, 1), 300) + [FAR] * 3
    frame = pd.DataFrame({"end": pd.Series(cells, dtype=object)})
    doc = distribution_snapshot_document(frame)
    spec = load_spec({"name": "end", "type": "statistical"}, snapshot=doc)
    cfg = {
        "tables": [
            {
                "name": "t",
                "row_count": 10,
                "generate_columns": [{"name": "end", "type": "statistical"}],
            }
        ]
    }
    with pytest.raises(GenerationAdmissionError) as caught:
        classify_window_table(cfg, "t", statistical_specs={("t", "end"): spec})
    assert caught.value.code == UNBOUNDED
    assert "9999" not in str(caught.value)


# 6. a trailing Z is a zoned bound on every Python version
@pytest.mark.parametrize("text", ["2020-05-05T10:00:00Z", "2020-05-05T10:00:00z"])
def test_r1_a_trailing_z_bound_is_zoned_on_every_python(text: str) -> None:
    assert bound_problem({"min": text}, "min") is BoundProblem.AWARE
