"""`draw_size` and `offset_from_index`: every day of a window but 0, each picked by one index."""

from __future__ import annotations

import numpy as np
import pytest

from decoy_engine.transforms.date_shift import draw_size, offset_from_index

WINDOWS = [(low, high) for low in range(-6, 7) for high in range(low, 7) if (low, high) != (0, 0)]


@pytest.mark.parametrize(("low", "high"), WINDOWS)
def test_the_indexes_are_the_days_of_the_window_without_zero(low: int, high: int) -> None:
    wanted = [day for day in range(low, high + 1) if day != 0]
    assert draw_size(low, high) == len(wanted)
    got = [offset_from_index(i, low, high) for i in range(draw_size(low, high))]
    assert got == wanted
    assert {type(day) for day in got} == {int}


@pytest.mark.parametrize(("low", "high"), WINDOWS)
def test_an_array_of_indexes_gives_the_same_days(low: int, high: int) -> None:
    indexes = np.arange(draw_size(low, high), dtype=np.int64)
    got = offset_from_index(indexes, low, high)
    assert got.dtype == np.int64
    assert got.tolist() == [day for day in range(low, high + 1) if day != 0]


def test_one_window_per_row() -> None:
    low, high = np.array([-2, 0, -4]), np.array([4, 6, 2])
    assert draw_size(low, high).tolist() == [6, 6, 6]
    assert offset_from_index(np.array([2, 0, 5]), low, high).tolist() == [1, 1, 2]


def test_a_window_of_zero_days_has_nothing_to_draw() -> None:
    assert draw_size(0, 0) == 0
