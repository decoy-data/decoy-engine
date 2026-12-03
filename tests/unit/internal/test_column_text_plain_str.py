"""`column_text` returns the same text whether a column takes the plain-`str` shortcut or the
per-cell path."""

from __future__ import annotations

from contextlib import nullcontext

import pandas as pd
import pytest

from decoy_engine.internal.cell_text import UnreadableCellError, column_text


def _has_infer_string() -> bool:
    try:
        pd.get_option("future.infer_string")
    except pd.errors.OptionError:
        return False
    return True


class _Loud(str):
    def __str__(self) -> str:
        return "loud"


def test_a_plain_str_column_reads_as_written_with_nulls_dropped() -> None:
    series = pd.Series(["a@x.io", None, "123-45-6789"], index=[4, 5, 6], dtype=object)
    out = column_text(series)
    assert out.tolist() == ["a@x.io", "123-45-6789"]
    assert out.index.tolist() == [4, 6]


def test_the_result_is_a_new_series() -> None:
    series = pd.Series(["a", "b"], dtype=object)
    out = column_text(series)
    out.iloc[0] = "z"
    assert series.iloc[0] == "a"


def test_bytes_among_strings_are_still_decoded() -> None:
    series = pd.Series(["a", b"b@x.io"], dtype=object)
    assert column_text(series).tolist() == ["a", "b@x.io"]


def test_undecodable_bytes_among_strings_still_refuse() -> None:
    with pytest.raises(UnreadableCellError):
        column_text(pd.Series(["a", b"\xff"], dtype=object))


def test_a_str_subclass_keeps_its_own_str() -> None:
    assert column_text(pd.Series(["a", _Loud("b")], dtype=object)).tolist() == ["a", "loud"]


def test_numbers_among_strings_read_as_str() -> None:
    assert column_text(pd.Series(["a", 7], dtype=object)).tolist() == ["a", "7"]


@pytest.mark.parametrize("infer_string", [False, True])
def test_the_result_dtype_matches_the_per_cell_path(infer_string: bool) -> None:
    # `factorize` on an object column compares strings only up to an embedded NUL, while the
    # inferred string dtype keeps them apart. Losing that dtype would merge these distinct
    # cells and hide two SSNs from the detector.
    cells = ["123-45-6789\x00suffix", "123-45-6789", "123-45-6789"]
    if infer_string and not _has_infer_string():
        pytest.skip("this pandas has no string inference option")
    context = pd.option_context("future.infer_string", True) if infer_string else nullcontext()
    with context:
        series = pd.Series(cells, dtype=object)
        out = column_text(series)
        expected = series.map(lambda c: c)
        assert out.dtype == expected.dtype
        if infer_string:
            assert pd.factorize(out)[0].tolist() == [0, 1, 1]


def test_an_empty_column_matches_the_per_cell_path() -> None:
    series = pd.Series([None], dtype=object)
    assert column_text(series).dtype == series.iloc[:0].map(lambda c: c).dtype
