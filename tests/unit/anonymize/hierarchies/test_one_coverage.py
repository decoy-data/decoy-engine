"""One coverage decision for check and generalize, and the input normalization before it."""

from __future__ import annotations

import datetime
import re
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.anonymize.hierarchies import (
    Hierarchy,
    category_hierarchy,
    check_hierarchy,
    date_hierarchy,
    interval_hierarchy,
    prefix_hierarchy,
)

from ._cols import labels, obj

LONE = "A" + chr(0xD800)


def test_check_and_generalize_agree_on_a_mixed_column() -> None:
    h = prefix_hierarchy(2)
    column = obj(["ab", "cd", LONE, 7, None, "toolong", ["x"]])
    report = check_hierarchy(h, column)
    with pytest.raises(ValueError, match=r"(\d+) rows") as exc:
        h.generalize(column, 1)
    assert int(re.search(r"(\d+) rows", str(exc.value)).group(1)) == report.rows_not_covered  # type: ignore[union-attr]
    assert report.rows_not_covered == 4 and not report.covers_column


def test_lone_surrogate_prefix_is_uncovered_not_a_leak() -> None:
    h = prefix_hierarchy(2)
    column = obj([LONE])
    assert check_hierarchy(h, column).rows_not_covered == 1
    with pytest.raises(ValueError) as exc:
        h.generalize(column, 1)
    assert "ud800" not in str(exc.value).lower() and chr(0xD800) not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_category_label_must_be_utf8() -> None:
    with pytest.raises(ValueError, match="UTF-8") as exc:
        category_hierarchy([("a", chr(0xD800))])
    assert chr(0xD800) not in str(exc.value)


def test_nullable_float_nan_is_null_on_every_route() -> None:
    h = interval_hierarchy((5,))
    typed = pd.Series(pd.array([1.0, np.nan, None, 7.0], dtype="Float64"))
    arrow = pa.array([1.0, float("nan"), None, 7.0])
    assert check_hierarchy(h, typed).rows_not_covered == 0
    assert check_hierarchy(h, typed) == check_hierarchy(h, arrow)
    assert labels(h.generalize(typed, 1)) == labels(h.generalize(arrow, 1))


def test_nan_inside_a_nullable_float_mask_counts_as_null() -> None:
    h = interval_hierarchy((5,))
    values = pd.arrays.FloatingArray(np.array([1.0, np.nan, 7.0]), np.array([False, False, False]))
    report = check_hierarchy(h, pd.Series(values))
    assert (report.rows_null, report.rows_not_covered) == (1, 0)


def test_dst_fold_times_stay_distinct() -> None:
    zone = ZoneInfo("America/New_York")
    first = datetime.datetime(2024, 11, 3, 1, 30, tzinfo=zone, fold=0)
    second = datetime.datetime(2024, 11, 3, 1, 30, tzinfo=zone, fold=1)
    h = date_hierarchy()
    as_object = check_hierarchy(h, obj([first, second]))
    as_arrow = check_hierarchy(
        h, pa.array([first, second], type=pa.timestamp("us", tz="America/New_York"))
    )
    assert as_object.classes_per_level[0] == as_arrow.classes_per_level[0] == 2
    assert as_object.classes_per_level[1] == as_arrow.classes_per_level[1] == 1


class _DropsALabel(Hierarchy):
    kind = "drops"

    @property
    def height(self) -> int:
        return 2

    def _covers(self, value: Any) -> bool:
        return True

    def _labels(self, values: Any, level: int) -> list[str]:
        return ["x"]


def test_a_subclass_that_drops_a_label_is_refused_by_both() -> None:
    column = obj(["aa", "bb"])
    with pytest.raises(ValueError, match="one label per value"):
        check_hierarchy(_DropsALabel(), column)
    with pytest.raises(ValueError, match="one label per value"):
        _DropsALabel().generalize(column, 1)


def _dictionary(indices: list[int | None], words: list[str | None], *, ordered: bool) -> pa.Array:
    return pa.DictionaryArray.from_arrays(
        pa.array(indices, type=pa.int8()), pa.array(words, type=pa.string()), ordered=ordered
    )


def _same_chunks(out: Any, column: pa.ChunkedArray) -> None:
    assert out is column
    for got, want in zip(out.chunks, column.chunks, strict=True):
        assert got.type == want.type and got.type.ordered == want.type.ordered
        assert got.dictionary.equals(want.dictionary) and got.indices.equals(want.indices)


def test_level_zero_returns_the_input_unchanged() -> None:
    source = _dictionary([1, 0], ["abc", "abd", "abe"], ordered=True)
    column = pa.chunked_array([source])
    out = prefix_hierarchy(3).generalize(column, 0)
    _same_chunks(out, column)
    assert out.chunk(0).dictionary.to_pylist() == ["abc", "abd", "abe"]
    assert out.chunk(0).type.ordered
    assert prefix_hierarchy(3).generalize(source, 0) is source


def test_level_zero_keeps_a_null_dictionary_entry() -> None:
    column = pa.chunked_array([_dictionary([0, 1], ["abc", None], ordered=False)])
    _same_chunks(prefix_hierarchy(3).generalize(column, 0), column)


def test_level_zero_keeps_ordered_chunks_with_different_dictionaries() -> None:
    column = pa.chunked_array(
        [
            _dictionary([0, 1], ["bb", "cc"], ordered=True),
            _dictionary([0, 1], ["aa", "bb"], ordered=True),
        ]
    )
    _same_chunks(prefix_hierarchy(2).generalize(column, 0), column)


def test_level_zero_wide_chunk_dictionaries_stay_as_given() -> None:
    def chunk(start: int) -> pa.Array:
        words = pa.array([f"w{n:03d}" for n in range(start, start + 100)])
        return words.dictionary_encode().cast(pa.dictionary(pa.int8(), pa.string()))

    column = pa.chunked_array([chunk(0), chunk(100)])
    _same_chunks(prefix_hierarchy(4).generalize(column, 0), column)


def test_a_dropped_label_is_refused_on_an_all_null_column_too() -> None:
    column = obj([None])
    with pytest.raises(ValueError, match="one label per value"):
        check_hierarchy(_DropsALabel(), column)
    with pytest.raises(ValueError, match="one label per value"):
        _DropsALabel().generalize(column, 1)
