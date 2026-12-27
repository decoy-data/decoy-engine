"""What a user is told about `date_shift` `group_by`: a missing column and empty group values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError
from tests.acceptance.date_never_real._support import FORMAT, column, moved, result

VISITS = pa.table(
    {
        "mrn": ["M1", None, "M1", None, "M2"],
        "in": ["2024-01-02", "2024-01-09", "2024-02-02", "2024-03-02", "2024-04-02"],
    }
)
MRN = {"name": "mrn", "strategy": "passthrough"}


def _shift(name: str, **config: Any) -> dict[str, Any]:
    return column(name, "date_shift", min_days=-30, max_days=30, date_format=FORMAT, **config)


def _warnings(run: Any) -> list[Any]:
    return [w for w in run.warnings if w.code == "date_shift_group_value_empty"]


@pytest.mark.parametrize("group_by", ["mrn", "patient"])
def test_a_group_column_the_table_lacks_is_refused_with_the_fix(
    group_by: str, tmp_path: Path
) -> None:
    with pytest.raises(PlanCompileError) as caught:
        result(tmp_path, VISITS.select(["in"]), [_shift("in", group_by=group_by)])
    assert caught.value.code == "date_shift_missing_group_by_ref"
    assert str(caught.value) == (
        "group_by must name a column of the same table. Add that column to the table, or remove "
        "group_by."
    )
    assert caught.value.path == "tables.t.columns.in.provider_config.group_by"


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_rows_with_an_empty_group_value_are_counted(route: str, tmp_path: Path) -> None:
    run = result(tmp_path, VISITS, [MRN, _shift("in", group_by="mrn")], route)
    assert [(w.column, dict(w.detail)) for w in _warnings(run)] == [
        ("in", {"table": "t", "group_by": "mrn", "rows": 2})
    ]
    shifts = moved(VISITS["in"].to_pylist(), run.outputs["t"]["in"].to_pylist())
    assert shifts[0] == shifts[2]
    assert 0 not in shifts


@pytest.mark.parametrize("empty", ["", " ", "\t "])
@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_an_empty_or_blank_text_is_no_group_value(route: str, empty: str, tmp_path: Path) -> None:
    """Such a row shifts as a row with a null group value does, by its own date, and is counted."""
    days = [f"2024-05-{number:02}" for number in range(1, 21)]
    outputs = {}
    for name, value in (("null", None), ("text", empty)):
        table = pa.table({"mrn": pa.array(["M1", "M1", *[value] * 18], pa.string()), "in": days})
        run = result(tmp_path / name, table, [MRN, _shift("in", group_by="mrn")], route)
        assert [w.detail["rows"] for w in _warnings(run)] == [18]
        outputs[name] = run.outputs["t"]["in"].to_pylist()
    assert outputs["text"] == outputs["null"]
    shifts = moved(days, outputs["text"])
    assert shifts[0] == shifts[1]
    assert len(set(shifts[2:])) > 1


def test_a_list_in_the_group_column_is_a_value(tmp_path: Path) -> None:
    table = pa.table({"mrn": [["a", "b"]], "in": pa.array([None], pa.string())})
    run = result(tmp_path, table, [MRN, _shift("in", group_by="mrn")])
    assert run.outputs["t"]["in"].to_pylist() == [None]
    assert _warnings(run) == []


def test_no_warning_when_each_row_has_a_group_value(tmp_path: Path) -> None:
    full = VISITS.set_column(0, "mrn", pa.array(["M1", "M1", "M2", "M2", "M3"]))
    assert _warnings(result(tmp_path, full, [MRN, _shift("in", group_by="mrn")])) == []


def test_no_warning_without_group_by(tmp_path: Path) -> None:
    assert _warnings(result(tmp_path, VISITS, [MRN, _shift("in")])) == []
