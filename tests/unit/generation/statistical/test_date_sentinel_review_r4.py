"""DATE-RANGE-SENTINEL S7 review round 4: year ends, buckets outside the bounds, stored ranges."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.contracts.distribution_snapshot import DatetimeBucket
from decoy_engine.generation.statistical import StatisticalSpecError, load_spec, sample_column
from decoy_engine.generation.statistical._datetime_bounds import has_closed_bucket
from decoy_engine.generators.columns import ColumnGenerator
from decoy_engine.profiling._snapshot_values import distribution_snapshot_document

UNBOUNDED = reasons.plan.GENERATION_UNBOUNDED_COLUMN


def _doc(cells: list[Any], declared: list[str] | None) -> dict[str, Any]:
    column = pd.Series(cells, dtype=object)
    if cells and isinstance(cells[0], datetime):
        column = pd.Series(pd.to_datetime(cells))
    frame = pd.DataFrame({"d": column})
    if declared is None:
        return distribution_snapshot_document(frame, include_values=True)
    return distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"d": declared}
    )


def _dist(doc: dict[str, Any], days: list[str], rows: int) -> pd.Series:
    cfg = {
        "name": "d",
        "type": "distribution",
        "snapshot_document": doc,
        "source_column": "d",
        **({"preserve_values": days} if days else {}),
    }
    return ColumnGenerator(seed=3).generate_column(rows, cfg, "t", {})


# 1. the year span ends on its last nanosecond, not on the next year's first
def test_r4_the_vector_sampler_never_emits_the_next_year() -> None:
    days = ["1900-01-01"]
    doc = _doc([datetime(2020, 12, 31, 23, 59, 59, 999999), datetime(2022, 6, 1)] * 5, days)
    out = pd.to_datetime(_dist(doc, days, 100_000))
    assert int((out.dt.year == 2021).sum()) == 0


# 2. a weighted bucket wholly outside the fitted bounds has no window
def test_r4_a_bucket_outside_the_bounds_is_closed() -> None:
    bucket = DatetimeBucket(2020, 2020, 5)
    low, high = datetime(2021, 3, 1), datetime(2021, 6, 1)
    assert has_closed_bucket([bucket], low, high, frozenset({date(1900, 1, 1)}))
    assert not has_closed_bucket(
        [bucket], datetime(2020, 3, 1), high, frozenset({date(1900, 1, 1)})
    )


def test_r4_sampling_a_bucket_outside_the_bounds_is_a_coded_refusal() -> None:
    days = ["1900-01-01"]
    doc = _doc([date(2020, 1, 1 + i % 20) for i in range(40)], days)
    stats = doc["columns"]["d"]["stats"]
    stats["min"], stats["max"] = "2021-03-01T00:00:00", "2021-06-01T00:00:00"
    spec = load_spec({"name": "d", "preserve_values": days}, snapshot=doc)
    with pytest.raises(StatisticalSpecError) as caught:
        sample_column(spec, 10, col_seed=1)
    assert caught.value.code == UNBOUNDED


# 3. a stored multi-year bucket is chosen once, so a closed year inside it cannot crash a draw
def test_r4_a_multi_year_bucket_with_a_closed_year_still_draws() -> None:
    days = ["2021-01-01"]
    cells = [date(2020, 1, 1) + timedelta(days=i * 3) for i in range(100)] + [date(2021, 1, 1)] * 20
    doc = _doc(cells, days)
    stats = doc["columns"]["d"]["stats"]
    stats["year_bins"] = [{"start_year": 2020, "end_year": 2021, "count": 100}]
    stats["max"] = "2021-01-01T00:00:00"
    out = pd.to_datetime(_dist(doc, days, 3000))
    ordinary = out[out.dt.date != date(2021, 1, 1)]
    assert len(ordinary) > 0 and (ordinary.dt.year == 2020).all()


# R5: a stored bucket wider than int64 nanoseconds, and a closed bucket with no declaration
def test_r5_a_four_century_bucket_draws_without_overflow() -> None:
    days = ["1600-01-01"]
    cells = [date(1700, 1, 1) + timedelta(days=i * 500) for i in range(290)] + [
        date(1600, 1, 1)
    ] * 10
    doc = _doc(cells, days)
    stats = doc["columns"]["d"]["stats"]
    stats["year_bins"] = [{"start_year": 1700, "end_year": 2100, "count": 290}]
    stats["max"] = "2100-12-31T00:00:00"
    out = _dist(doc, days, 2000)
    # The far sentinel makes this an object column, so filter it before any datetime conversion.
    ordinary = [v for v in out if pd.notna(v) and v.date() != date(1600, 1, 1)]
    assert ordinary and all(1700 <= v.year <= 2100 for v in ordinary)


def test_r5_a_bucket_outside_the_bounds_without_a_declaration_is_a_coded_refusal() -> None:
    doc = _doc([date(2020, 1, 1 + i % 20) for i in range(40)], None)
    stats = doc["columns"]["d"]["stats"]
    stats["min"], stats["max"] = "2021-03-01T00:00:00", "2021-06-01T00:00:00"
    with pytest.raises(Exception) as caught:
        _dist(doc, [], 10)
    assert getattr(caught.value, "code", None) == UNBOUNDED
