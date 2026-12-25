"""The day-bound rule: exact integers, the size limit, and the windows that are refused."""

from __future__ import annotations

import ast
import datetime as dt
from enum import IntEnum
from pathlib import Path
from typing import Any

import pytest

import decoy_engine
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.date_shift import (
    MAX_ABS_SHIFT_DAYS,
    shift_window,
    shift_window_problem,
)
from decoy_engine.transforms.windowed_date import WindowedDateConfig


class _Days(IntEnum):
    SEVEN = 7


class _NeverEqual(int):
    def __eq__(self, other: object) -> bool:
        return False

    __hash__ = int.__hash__


_NOT_INTEGERS: list[Any] = [False, True, 0.4, 1.0, "7", "", None, [1], _Days.SEVEN, _NeverEqual(3)]


@pytest.mark.parametrize("value", _NOT_INTEGERS)
@pytest.mark.parametrize("key", ["min_days", "max_days"])
def test_a_bound_that_is_not_exactly_an_int_is_invalid(key: str, value: Any) -> None:
    assert shift_window_problem({key: value}) == f"{key}_invalid"


@pytest.mark.parametrize(
    ("low", "high"),
    [(-1, 0), (0, 1), (5, 5), (-5, -5), (30, -30), (-36_500, 36_500), (36_500, 36_500)],
)
def test_an_integer_pair_other_than_zero_zero_is_accepted(low: int, high: int) -> None:
    assert shift_window_problem({"min_days": low, "max_days": high}) is None


def test_the_window_zero_zero_is_refused_at_max_days() -> None:
    assert shift_window_problem({"min_days": 0, "max_days": 0}) == "window_zero"
    with pytest.raises(PlanCompileError) as exc:
        shift_window({"min_days": 0, "max_days": 0})
    assert exc.value.path == "provider_config.max_days"


@pytest.mark.parametrize(
    "cfg",
    [
        {"min_days": 0},
        {"max_days": 0},
        {"min_days": 5, "max_days": 5},
        {"min_days": 1, "max_days": 0},
    ],
)
def test_a_window_holding_a_day_other_than_zero_is_accepted(cfg: dict[str, Any]) -> None:
    assert shift_window_problem(cfg) is None


@pytest.mark.parametrize("jitter", [0, -1])
def test_a_jitter_days_below_one_is_invalid(jitter: int) -> None:
    assert shift_window_problem({"jitter_days": jitter}) == "jitter_days_invalid"


def test_a_jitter_days_of_one_is_accepted() -> None:
    assert shift_window_problem({"jitter_days": 1}) is None


@pytest.mark.parametrize(
    ("cfg", "problem"),
    [
        ({"min_days": -36_501}, "min_days_out_of_range"),
        ({"max_days": 36_501}, "max_days_out_of_range"),
        ({"jitter_days": 36_501}, "jitter_days_out_of_range"),
    ],
)
def test_a_bound_past_36500_days_is_out_of_range(cfg: dict[str, Any], problem: str) -> None:
    assert MAX_ABS_SHIFT_DAYS == 36_500
    assert shift_window_problem(cfg) == problem


@pytest.mark.parametrize("key", ["min_days", "max_days"])
def test_windowed_date_has_the_same_size_limit(key: str) -> None:
    over = {"min_days": -36_501, "max_days": 36_501}[key]
    with pytest.raises(PlanCompileError) as exc:
        WindowedDateConfig.from_dict({"anchor": "a", "min_days": -5, "max_days": 5, key: over})
    assert exc.value.code == "windowed_date_window_out_of_range"
    WindowedDateConfig.from_dict({"anchor": "a", "min_days": -36_500, "max_days": 36_500})


@pytest.mark.parametrize("module", ["date_shift", "text_mask", "windowed_date"])
def test_no_int_call_is_applied_to_a_day_bound(module: str) -> None:
    path = Path(decoy_engine.__file__).parent / "transforms" / f"{module}.py"
    keys = ("min_days", "max_days", "jitter_days")
    found = [
        node.lineno
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "int"
        and any(key in ast.unparse(arg) for key in keys for arg in node.args)
    ]
    assert found == []


# Every full-date form with a two-digit year: month and day, day of year, a week number with
# each weekday directive, and the locale date.
_TWO_DIGIT_YEAR_FORMS = [
    "%y-%m-%d",
    "%y-%b-%d",
    "%y-%B-%d",
    "%y-%j",
    "%x",
    *[f"%y-{week}-{day}" for week in ("%U", "%W") for day in ("%w", "%a", "%A", "%u")],
]


@pytest.mark.parametrize("date_format", _TWO_DIGIT_YEAR_FORMS)
def test_a_shift_within_the_limit_is_written_as_a_different_text(date_format: str) -> None:
    """For a start date from 1969 to 2068 and a non-zero shift of either sign, at most
    `MAX_ABS_SHIFT_DAYS` days, the shifted date's text differs from the start date's text."""
    first, last = dt.date(1969, 1, 1).toordinal(), dt.date(2068, 12, 31).toordinal()
    latest: dict[str, int] = {}
    for day in range(first - MAX_ABS_SHIFT_DAYS, last + MAX_ABS_SHIFT_DAYS + 1):
        text = dt.date.fromordinal(day).strftime(date_format)
        other = latest.get(text)
        latest[text] = day
        # Neighbouring days with one text are the closest pair; a start date is on either side.
        if other is not None and (first <= other <= last or first <= day <= last):
            assert day - other > MAX_ABS_SHIFT_DAYS, (other, day)
