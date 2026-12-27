"""A masked date is never the real date: `date_shift` on every route, and `text_mask` date spans."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.transforms.text_mask import mask_cell
from tests.acceptance.date_never_real._support import (
    FORMAT,
    ROUTES,
    column,
    days,
    masked,
    moved,
    text,
)

KEY = bytes(range(32))
WINDOWS: dict[str, tuple[dict[str, int], set[int]]] = {
    "both_sides": ({"min_days": -3, "max_days": 3}, {-3, -2, -1, 1, 2, 3}),
    "jitter": ({"jitter_days": 2}, {-2, -1, 1, 2}),
    "reversed": ({"min_days": 2, "max_days": -1}, {-1, 1, 2}),
    "from_zero": ({"min_days": 0, "max_days": 4}, {1, 2, 3, 4}),
    "to_zero": ({"min_days": -4, "max_days": 0}, {-4, -3, -2, -1}),
    "zero_or_one": ({"min_days": 0, "max_days": 1}, {1}),
    "minus_one_or_zero": ({"min_days": -1, "max_days": 0}, {-1}),
    "without_zero": ({"min_days": 2, "max_days": 4}, {2, 3, 4}),
    "one_day": ({"min_days": 3, "max_days": 3}, {3}),
}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("window", sorted(WINDOWS))
def test_every_date_moves_and_every_other_day_of_the_window_is_used(
    window: str, route: str, tmp_path: Path
) -> None:
    bounds, allowed = WINDOWS[window]
    source = text(days(400))
    out = masked(
        tmp_path,
        pa.table({"d": source}),
        [column("d", "date_shift", date_format=FORMAT, **bounds)],
        route,
    )
    assert set(moved(source, out["d"].to_pylist())) == allowed


@pytest.mark.parametrize("route", ROUTES)
def test_a_date_typed_column_moves_as_its_text_does(route: str, tmp_path: Path) -> None:
    dates = days(400)
    bounds = {"min_days": -3, "max_days": 3}
    typed = masked(
        tmp_path / "typed",
        pa.table({"d": pa.array(dates, pa.date32())}),
        [column("d", "date_shift", **bounds)],
        route,
    )
    written = masked(
        tmp_path / "text",
        pa.table({"d": text(dates)}),
        [column("d", "date_shift", date_format=FORMAT, **bounds)],
        route,
    )
    out = [day.isoformat() for day in typed["d"].to_pylist()]
    assert out == written["d"].to_pylist()
    assert 0 not in moved(text(dates), out)


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_no_patient_keeps_the_real_dates_and_every_stay_keeps_its_length(
    route: str, tmp_path: Path
) -> None:
    patients = 600
    admitted = text(days(patients, step=3))
    left = text([day for day in days(patients + 3, step=3)][3:])  # nine days later
    table = pa.table({"mrn": [f"M{i}" for i in range(patients)], "in": admitted, "out": left})
    shift = {"min_days": -30, "max_days": 30, "date_format": FORMAT, "group_by": "mrn"}
    out = masked(
        tmp_path,
        table,
        [
            {"name": "mrn", "strategy": "passthrough"},
            column("in", "date_shift", **shift),
            column("out", "date_shift", **shift),
        ],
        route,
    )
    first, last = moved(admitted, out["in"].to_pylist()), moved(left, out["out"].to_pylist())
    assert 0 not in first
    assert first == last


@pytest.mark.parametrize("route", ROUTES)
def test_a_date_inside_a_json_cell_moves(route: str, tmp_path: Path) -> None:
    source = text(days(300))
    leaf: dict[str, Any] = {
        "target": "$.seen",
        "strategy": "date_shift",
        "strategy_config": {"min_days": -1, "max_days": 1, "date_format": FORMAT},
    }
    out = masked(
        tmp_path,
        pa.table({"d": [json.dumps({"seen": day}) for day in source]}),
        [column("d", "nested", **leaf)],
        route,
    )
    got = [json.loads(cell)["seen"] for cell in out["d"].to_pylist()]
    assert set(moved(source, got)) == {-1, 1}


def test_a_zoned_timestamp_moves(tmp_path: Path) -> None:
    source = (
        pa.array(days(300), pa.date32()).cast(pa.timestamp("us")).cast(pa.timestamp("us", "UTC"))
    )
    out = masked(
        tmp_path, pa.table({"d": source}), [column("d", "date_shift", min_days=-1, max_days=1)]
    )
    gaps = [(a - b).days for a, b in zip(out["d"].to_pylist(), source.to_pylist(), strict=True)]
    assert set(gaps) == {-1, 1}


def test_a_date_in_free_text_moves() -> None:
    source = text(days(300))
    out = [
        mask_cell(
            f"seen {day} again",
            KEY,
            extra_spans=[_span(day)],
            unmatched_span_policy="passthrough",
            cfg={"min_days": -1, "max_days": 1},
        )
        for day in source
    ]
    assert set(moved(source, [cell.split()[1] for cell in out])) == {-1, 1}


def _span(day: str) -> Any:
    from decoy_engine.detection.detectors import Span

    return Span(start=5, end=5 + len(day), detector_id="iso_date", matched_text=day)


def test_each_non_zero_shift_has_the_same_chance(tmp_path: Path) -> None:
    """20,000 dates over the 60 non-zero days of -30 to 30: chi-square with 59 degrees of freedom
    stays under its 99.99 percent point."""
    source = text(days(20_000))
    out = masked(
        tmp_path,
        pa.table({"d": source}),
        [column("d", "date_shift", min_days=-30, max_days=30, date_format=FORMAT)],
    )
    seen = Counter(moved(source, out["d"].to_pylist()))
    assert set(seen) == set(range(-30, 31)) - {0}
    expected = len(source) / 60
    assert sum((count - expected) ** 2 / expected for count in seen.values()) < 107.0
