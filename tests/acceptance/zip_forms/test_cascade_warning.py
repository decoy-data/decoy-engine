"""`geo_generalize_cascade` counts the rows below the first step of the configured cascade."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

LARGE, OTHER_LARGE, SMALL = "60601", "60602", "03601"
HERE, FAR = "47.6205,-122.3493", "25.7617,-80.1918"


def _counts(folder: Path, cells: list[str | None], **config: Any) -> list[dict[str, Any]]:
    folder.mkdir(exist_ok=True)
    column = {"name": "place", "strategy": "geo_generalize", "provider_config": config}
    table = pa.table({"place": pa.array(cells, pa.string())})
    result = run(folder, {"t": (table, [column])}, **dict(ROUTE_KWARGS["full_frame"]))
    return [dict(w.detail) for w in result.warnings if w.code == "geo_generalize_cascade"]


ZIP_CASES: dict[str, tuple[list[str], int, list[str], dict[str, int]]] = {
    "zip3-state": (
        ["zip3", "state", "suppress"],
        2,
        [LARGE, OTHER_LARGE, SMALL, "03602", "05901"],
        {"rows_generalized": 3, "rows_state": 2, "rows_suppressed": 1},
    ),
    "zip3": (
        ["zip3", "suppress"],
        20_000,
        [LARGE, OTHER_LARGE, SMALL],
        {"rows_generalized": 1, "rows_suppressed": 1},
    ),
    "zip5": (
        ["zip5", "zip3", "suppress"],
        2,
        [LARGE, LARGE, OTHER_LARGE, SMALL],
        {"rows_generalized": 2, "rows_zip3": 1, "rows_suppressed": 1},
    ),
}


@pytest.mark.parametrize("case", ZIP_CASES)
def test_only_rows_below_the_first_zip_step_count(case: str, tmp_path: Path) -> None:
    cascade, threshold, cells, expected = ZIP_CASES[case]
    config = {"type": "zip", "cascade": cascade, "k_threshold": threshold}
    assert _counts(tmp_path / "mixed", cells, **config) == [expected]
    assert _counts(tmp_path / "first", [LARGE, LARGE], **config) == []


def test_only_rows_below_the_first_grid_step_count(tmp_path: Path) -> None:
    pytest.importorskip("h3")
    config = {"type": "lat_lng", "cascade": ["h3_resolution_7", "suppress"], "k_threshold": 2}
    assert _counts(tmp_path / "mixed", [HERE, HERE, FAR], **config) == [
        {"rows_generalized": 1, "rows_suppressed": 1}
    ]
    assert _counts(tmp_path / "first", [HERE, HERE], **config) == []


@pytest.mark.parametrize("cell", ["NaN,0", "0,inf", "somewhere"])
def test_a_cell_that_is_no_coordinate_is_suppressed_and_counted(tmp_path: Path, cell: str) -> None:
    pytest.importorskip("h3")
    config = {"type": "lat_lng", "cascade": ["h3_resolution_7", "suppress"], "k_threshold": 2}
    assert _counts(tmp_path, [HERE, HERE, cell], **config) == [
        {"rows_generalized": 1, "rows_suppressed": 1}
    ]


def test_a_cascade_of_suppress_alone_has_nothing_below_it(tmp_path: Path) -> None:
    assert _counts(tmp_path, [LARGE, SMALL], type="zip", cascade=["suppress"]) == []


def test_a_cell_that_is_no_zip_took_no_step(tmp_path: Path) -> None:
    """It has its own warning, and a blank or null cell has none."""
    cells = [LARGE, "2134", "", None]
    assert _counts(tmp_path, cells, type="zip", cascade=["zip3", "suppress"]) == []
