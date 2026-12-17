"""The checked gated write: retained values keep their value and kind, a kind mix is refused.

`gated_column` builds the whole column after a `when:` write from the values the gate left and
the values the handler produced at the selected positions. Fixtures hold a synthetic marker
where a retained source value would sit, so a refusal that quoted it would fail the test.
"""

from __future__ import annotations

import datetime
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._gated_string_guard import gated_column
from decoy_engine.execution.work_order.commits import stitch_rows

_CODE = "gated_string_output_on_numeric_unsupported"
_MARKER = "zq-retained-marker"


def _write(current: pd.Series | None, produced: list[Any], positions: list[int], n: int) -> Any:
    return gated_column(
        current,
        pd.Series(produced),
        np.array(positions, dtype=np.int64),
        n,
        table="t",
        column="c",
        strategy="faker",
    )


def _refused(current: pd.Series | None, produced: list[Any], positions: list[int], n: int) -> None:
    with pytest.raises(ExecutionError) as exc:
        _write(current, produced, positions, n)
    assert exc.value.code == _CODE
    assert _MARKER not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_int_beside_a_retained_string_is_refused_and_the_reverse() -> None:
    _refused(pd.Series(["a", _MARKER], dtype=object), [7], [0], 2)
    _refused(pd.Series([3, 9], dtype="int64"), ["x"], [0], 2)


def test_string_dtype_input_is_refused_not_scattered() -> None:
    _refused(pd.Series(["a", _MARKER], dtype="string"), [7], [0], 2)


def test_zero_match_and_full_replacement() -> None:
    both = _write(pd.Series(["a", _MARKER], dtype="string"), [7, 7], [0, 1], 2)
    assert list(both) == [7, 7] and both.dtype == "int64"


def test_retained_null_stays_in_position_and_integers_stay_integers() -> None:
    out = _write(pd.Series(["a", None], dtype=object), [7], [0], 2)
    assert out.dtype == "Int64"
    assert out.tolist() == [7, pd.NA]


def test_a_created_column_is_a_nullable_integer_with_nulls_elsewhere() -> None:
    out = _write(None, [7], [1], 3)
    assert out.dtype == "Int64"
    assert out.tolist() == [pd.NA, 7, pd.NA]


def test_same_kind_write_keeps_a_large_integer_exactly() -> None:
    big = 2**53 + 1
    out = _write(pd.Series([big, 5], dtype="int64"), [7], [1], 2)
    assert out.dtype == "int64"
    assert out.tolist() == [big, 7]


def test_float_beside_a_retained_large_integer_is_refused_before_assignment() -> None:
    _refused(pd.Series([2**53 + 1, 5], dtype="int64"), [0.5], [1], 2)


def test_integral_and_floating_never_share_a_column_even_inside_object_output() -> None:
    _refused(pd.Series([1, 2, 3], dtype="int64"), [1, 2.5], [0, 1], 3)
    _refused(pd.Series([3, 9, 1], dtype="int64"), [0.5], [0], 3)


def test_bool_and_integer_are_different_kinds() -> None:
    _refused(pd.Series([True, False], dtype="bool"), [7], [0], 2)
    _refused(pd.Series([3, 9], dtype="int64"), [True], [0], 2)
    _refused(
        pd.Series([3, 9, 1], dtype="int64"), pd.Series([True, 5], dtype=object).tolist(), [0, 1], 3
    )


def test_mixed_produced_values_on_a_full_replacement_are_refused() -> None:
    _refused(pd.Series([1, 2], dtype="int64"), ["a", 7], [0, 1], 2)


def test_all_null_produced_keeps_the_retained_type() -> None:
    out = _write(pd.Series([3, 9], dtype="int64"), [None], [0], 2)
    assert out.dtype == "Int64"
    assert out.tolist() == [pd.NA, 9]


def test_a_gate_over_only_null_rows_may_replace_the_kind() -> None:
    out = _write(pd.Series([1.0, None, 3.0]), ["a", "b"], [0, 2], 3)
    assert list(out) == ["a", None, "b"]


def test_dates_keep_their_type_and_order() -> None:
    d1, d2, d3 = (datetime.date(2020, 1, 15), datetime.date(2021, 5, 20), datetime.date(2022, 2, 2))
    out = _write(pd.Series([d1, d2], dtype=object), [d3], [0], 2)
    assert list(out) == [d3, d2]


def test_string_dtype_is_kept_when_the_kinds_match() -> None:
    out = _write(pd.Series(["a", _MARKER], dtype="string"), ["X"], [0], 2)
    assert str(out.dtype) == "string"
    assert list(out) == ["X", _MARKER]


def test_positions_not_labels_decide_and_duplicate_index_is_fine() -> None:
    df = pd.DataFrame({"c": ["a", "b", "c"]}, index=[5, 5, 5])
    stitch_rows(
        df, "c", pd.Series(["X", "Y"], index=[5, 5]), np.array([2, 0]), table="t", strategy="s"
    )
    assert df["c"].tolist() == ["Y", "b", "X"]


def test_stitch_rows_creates_a_column_and_refuses_without_touching_the_frame() -> None:
    df = pd.DataFrame({"c": ["a", _MARKER]})
    with pytest.raises(ExecutionError):
        stitch_rows(df, "c", pd.Series([7]), np.array([0]), table="t", strategy="s")
    assert df["c"].tolist() == ["a", _MARKER]
    stitch_rows(df, "new", pd.Series([7]), np.array([1]), table="t", strategy="s")
    assert df["new"].tolist() == [pd.NA, 7]


def test_unequal_unknown_kinds_are_refused() -> None:
    _refused(pd.Series([[1], [2]], dtype=object), [{"a": 1}], [0], 2)


def test_equal_unknown_kinds_pass() -> None:
    out = _write(pd.Series([[1], [2]], dtype=object), [[9]], [0], 2)
    assert [list(v) for v in out] == [[9], [2]]


def test_integers_beside_retained_floats_keep_float64_when_exact() -> None:
    # A pandas read of an integer column with a null is float64, so this is an integer source.
    out = _write(pd.Series([1.0, 2.0, None]), [7], [0], 3)
    assert out.dtype == "float64"
    assert out[0] == 7.0 and out[1] == 2.0 and np.isnan(out[2])


def test_integers_that_float64_cannot_hold_exactly_are_refused() -> None:
    _refused(pd.Series([1.0, 2.0, None]), [2**53 + 1], [0], 3)


@pytest.mark.parametrize(
    ("value", "passes"),
    [(2**53, True), (-(2**53), True), (2**53 + 1, False), (-(2**53 + 1), False)],
)
def test_float64_boundary_cells(value: int, passes: bool) -> None:
    current = pd.Series([1.0, 2.0, None])
    if passes:
        assert _write(current, [value], [0], 3)[0] == float(value)
    else:
        _refused(current, [value], [0], 3)
