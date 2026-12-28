"""FIT-CODES-TEXT slice E: the shared whole-cell and leading-zero masks and their consumers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.profiling import _scan_text_checks as scan_checks
from decoy_engine.profiling import ascii_digits_mask, leading_zero_mask, long_exponent_mask
from decoy_engine.profiling import cell_format as cf
from decoy_engine.profiling._scan_text_checks import count_leading_zeros

PADDED = ["007", "-01", "+01", "00", "0123456789"]
NOT_PADDED = ["0٣", "0", "0.5", "5", "10", "-0", "+0", " 07", "\u0660\u0661", "a07", ""]


def _mask(fn: Callable[[pd.Series], pd.Series], cells: list[Any]) -> list[bool]:
    return fn(pd.Series(cells, dtype="object")).tolist()


def test_leading_zero_mask_accepts_a_sign_a_zero_and_an_ascii_digit() -> None:
    assert all(_mask(leading_zero_mask, PADDED))
    assert not any(_mask(leading_zero_mask, NOT_PADDED))


def test_leading_zero_mask_is_false_for_missing_cells() -> None:
    assert _mask(leading_zero_mask, [None, np.nan, pd.NA, "007"]) == [False, False, False, True]


def test_the_scan_count_follows_the_mask() -> None:
    frame = pd.DataFrame({"c": [*PADDED, *NOT_PADDED, None]})
    assert count_leading_zeros([frame]) == {"c": len(PADDED)}


def test_the_scan_count_coerces_integer_columns_to_text() -> None:
    assert count_leading_zeros([pd.DataFrame({"n": [1, 20, 300]})]) == {"n": 0}


def test_the_old_scan_matcher_would_miss_signed_codes() -> None:
    # Non-vacuity for the mutation: `str.match(r"0\d")` counts neither `-01` nor `+01`
    # and counts the Unicode digit `0٣`.
    old = pd.Series(["-01", "+01", "0٣", "007"]).str.match(r"0\d", na=False).sum()
    assert int(old) == 2
    assert count_leading_zeros([pd.DataFrame({"c": ["-01", "+01", "0٣", "007"]})]) == {"c": 3}


def test_scan_delegates_to_the_shared_leading_zero_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        scan_checks, "leading_zero_mask", lambda s: pd.Series(True, index=s.index), raising=True
    )
    assert count_leading_zeros([pd.DataFrame({"c": ["a", "b"]})]) == {"c": 2}


def test_ascii_digits_mask_is_whole_cell_and_ascii_only() -> None:
    cells = ["007", "5", "-1", "+1", "0٣", "007\n", "", " 1", "1.5", "a1"]
    assert _mask(ascii_digits_mask, cells) == [
        True,
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
    ]


def test_ascii_digits_mask_is_false_for_missing_cells() -> None:
    assert _mask(ascii_digits_mask, [None, np.nan, pd.NA, "1"]) == [False, False, False, True]


def test_ascii_digits_mask_coerces_numbers_to_text() -> None:
    assert ascii_digits_mask(pd.Series([1, 20])).tolist() == [True, True]
    assert ascii_digits_mask(pd.Series([1.5, 2.0])).tolist() == [False, False]


def test_the_learner_delegates_to_the_shared_digit_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    cells = pd.Series(["ab", "cd"])
    assert "char_class" not in cf.learn_cell_format(cells, "freetext")
    monkeypatch.setattr(cf, "ascii_digits_mask", lambda s: pd.Series(True, index=s.index))
    assert cf.learn_cell_format(cells, "freetext")["char_class"] == "digits"


def test_the_learner_ignores_blanks_and_gives_all_blanks_no_class() -> None:
    assert cf.learn_cell_format(pd.Series(["12", "", "34"]), "freetext") == {
        "blank_count": 1,
        "char_class": "digits",
    }
    assert cf.learn_cell_format(pd.Series(["", ""]), "freetext") == {"blank_count": 2}


def test_long_exponent_mask_marks_the_cells_pandas_cannot_read() -> None:
    cells = ["1e2147483648", "8849e16348876223060ed1", "1e999999999", "x1e2147483648", None, np.nan]
    assert _mask(long_exponent_mask, cells) == [True, True, False, False, False, False]
    assert _mask(long_exponent_mask, []) == []
