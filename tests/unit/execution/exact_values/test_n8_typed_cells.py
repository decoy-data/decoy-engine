"""The leaf that builds a proven nested integer column from frame cells (EXACT-PRODUCED-INTS E3).

Every cell is checked against the proven type before Arrow builds it, and a refusal carries fixed
text with no cell, key or width. Values are synthetic.
"""

from __future__ import annotations

import traceback
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.internal.exact_values import (
    NotRepresentableError,
    keeps_proven_type,
    typed_cells,
)
from decoy_engine.internal.exact_values import _typed as typed_module
from tests.unit.execution.exact_values._n8_types import ELIGIBLE, INELIGIBLE

U64 = 2**64 - 1
I64_MIN = -(2**63)
LIST_U64 = pa.list_(pa.uint64())
LIST_I8 = pa.list_(pa.int8())
LIST_I32 = pa.list_(pa.int32())
LIST_I64 = pa.list_(pa.int64())


def _marker() -> str:
    """A text built at run time, so no fixture file or parameter id holds it."""
    return "-".join(["zq", "runtime", "marker"])


class _ArrowSpy:
    """Stands in for `pa` inside the leaf: counts the typed builds, optionally failing them."""

    def __init__(self, fail: BaseException | None = None) -> None:
        self.calls = 0
        self._fail = fail

    def array(self, *args: Any, **kwargs: Any) -> pa.Array:
        self.calls += 1
        if self._fail is not None:
            raise self._fail
        return pa.array(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(pa, name)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> _ArrowSpy:
    probe = _ArrowSpy()
    monkeypatch.setattr(typed_module, "pa", probe)
    return probe


def _refused(cells: Any, arrow_type: pa.DataType, **kw: Any) -> NotRepresentableError:
    with pytest.raises(NotRepresentableError) as caught:
        typed_cells(cells, arrow_type, **kw)
    return caught.value


@pytest.mark.parametrize("name", list(ELIGIBLE))
def test_n8_the_rule_admits_an_integer_only_nested_type(name: str) -> None:
    assert keeps_proven_type(ELIGIBLE[name]) is True


@pytest.mark.parametrize("name", list(INELIGIBLE))
def test_n8_the_rule_refuses_every_other_type(name: str) -> None:
    assert keeps_proven_type(INELIGIBLE[name]) is False


@pytest.mark.parametrize("name", list(INELIGIBLE))
def test_n8_the_builder_asks_the_same_rule_before_building_even_for_no_cells(
    name: str, spy: _ArrowSpy
) -> None:
    _refused([], INELIGIBLE[name])
    _refused([None], INELIGIBLE[name])
    assert spy.calls == 0


@pytest.mark.parametrize("name", list(ELIGIBLE))
def test_n8_every_admitted_type_builds_empty_and_all_null_input(name: str) -> None:
    arrow_type = ELIGIBLE[name]
    assert typed_cells([], arrow_type).type == arrow_type
    assert len(typed_cells([], arrow_type)) == 0
    built = typed_cells([None, np.nan, pd.NA], arrow_type)
    assert built.type == arrow_type
    assert built.to_pylist() == [None, None, None]


def test_n8_the_unsigned_maximum_a_null_child_a_null_row_and_an_empty_list_stay_distinct() -> None:
    built = typed_cells([[U64, None], [], None, [0]], LIST_U64)
    values = built.to_pylist()
    assert built.type == LIST_U64
    assert values == [[U64, None], [], None, [0]]
    assert type(values[0][0]) is int
    assert [v is None for v in values] == [False, False, True, False]


def test_n8_the_signed_minimum_and_maximum_of_each_width_are_kept() -> None:
    assert typed_cells([[-128, 127]], LIST_I8).to_pylist() == [[-128, 127]]
    assert typed_cells([[I64_MIN, 2**63 - 1]], LIST_I64).to_pylist() == [[I64_MIN, 2**63 - 1]]


@pytest.mark.parametrize(
    ("cells", "arrow_type"),
    [
        ([[128]], LIST_I8),
        ([[-129]], LIST_I8),
        ([[2**63]], LIST_I64),
        ([[I64_MIN - 1]], LIST_I64),
        ([[2**64]], LIST_U64),
        ([[-1]], LIST_U64),
        ([[2**31]], LIST_I32),
    ],
    ids=["i8_over", "i8_under", "i64_over", "i64_under", "u64_over", "u64_negative", "i32_over"],
)
def test_n8_an_integer_outside_its_declared_width_is_refused_before_arrow(
    cells: list[Any], arrow_type: pa.DataType, spy: _ArrowSpy
) -> None:
    _refused(cells, arrow_type)
    assert spy.calls == 0


@pytest.mark.parametrize(
    "child",
    [
        1.0,
        1.5,
        float("nan"),
        np.float64(2.0),
        np.float32(1.0),
        True,
        np.bool_(True),
        np.timedelta64(1, "s"),
        "1",
        b"1",
        pd.Timestamp(0),
        pd.NaT,
    ],
    ids=lambda v: f"{type(v).__name__}",
)
def test_n8_a_child_that_is_not_an_integer_is_refused_before_arrow(
    child: Any, spy: _ArrowSpy
) -> None:
    _refused([[child]], LIST_I64)
    assert spy.calls == 0


def test_n8_numpy_and_python_integers_both_pass() -> None:
    cells = [[np.int8(5), np.uint8(6), 7, np.int64(-8)]]
    assert typed_cells(cells, LIST_I64).to_pylist() == [[5, 6, 7, -8]]


@pytest.mark.parametrize("missing", [None, np.nan, pd.NA], ids=["none", "nan", "na"])
def test_n8_a_missing_row_is_a_null_row_in_a_list_and_an_object_array(missing: Any) -> None:
    as_list = typed_cells([[1], missing], LIST_I64)
    rows = np.empty(2, dtype=object)
    rows[0], rows[1] = [1], missing
    assert as_list.to_pylist() == typed_cells(rows, LIST_I64).to_pylist() == [[1], None]


@pytest.mark.parametrize("missing", [None, pd.NA], ids=["none", "na"])
def test_n8_a_missing_child_is_a_null_child(missing: Any) -> None:
    assert typed_cells([[1, missing, 3]], LIST_I64).to_pylist() == [[1, None, 3]]


def test_n8_a_nan_child_is_a_float_and_refused() -> None:
    _refused([[1, np.nan]], LIST_I64)


def test_n8_a_one_dimensional_integer_ndarray_is_checked_by_its_extremes(spy: _ArrowSpy) -> None:
    ok = np.array([-128, 127], dtype=np.int16)
    assert typed_cells([ok], LIST_I8).to_pylist() == [[-128, 127]]
    for bad in (np.array([0, 128], dtype=np.int16), np.array([-129, 0], dtype=np.int16)):
        _refused([bad], LIST_I8)
    big = np.array([U64], dtype=np.uint64)
    assert typed_cells([big], LIST_U64).to_pylist() == [[U64]]
    _refused([big], LIST_I64)
    assert spy.calls == 2


def test_n8_an_empty_ndarray_needs_no_reduction() -> None:
    cells = [
        np.array([], dtype=np.int64),
        np.array([], dtype=np.float64),
        np.array([], dtype=object),
    ]
    assert typed_cells(cells, LIST_I8).to_pylist() == [[], [], []]


def test_n8_a_float_or_bool_ndarray_is_refused() -> None:
    _refused([np.array([1.0, 2.0])], LIST_I64)
    _refused([np.array([True, False])], LIST_I64)
    _refused([np.array([[1, 2], [3, 4]])], LIST_I64)


def test_n8_an_object_ndarray_with_a_null_child_is_read_cell_by_cell() -> None:
    cell = np.empty(3, dtype=object)
    cell[:] = [U64, None, 5]
    assert typed_cells([cell], LIST_U64).to_pylist() == [[U64, None, 5]]


def test_n8_a_tuple_cell_is_a_list_and_a_scalar_cell_is_not() -> None:
    assert typed_cells([(1, 2)], LIST_I64).to_pylist() == [[1, 2]]
    _refused([5], LIST_I64)
    _refused(["ab"], LIST_I64)


def test_n8_a_fixed_size_list_checks_its_length_including_zero() -> None:
    three = pa.list_(pa.uint8(), 3)
    assert typed_cells([[1, 2, 3], None], three).to_pylist() == [[1, 2, 3], None]
    _refused([[1, 2]], three)
    _refused([[1, 2, 3, 4]], three)
    _refused([[]], three)
    zero = pa.list_(pa.uint8(), 0)
    assert typed_cells([[], None], zero).to_pylist() == [[], None]
    _refused([[1]], zero)


def test_n8_a_struct_reads_a_dict_and_an_absent_nullable_field_is_null() -> None:
    struct = pa.struct([("a", pa.int64()), ("b", pa.list_(pa.int8()))])
    built = typed_cells([{"a": 1, "b": [2, None]}, {"a": 3}, {}, None], struct)
    assert built.to_pylist() == [
        {"a": 1, "b": [2, None]},
        {"a": 3, "b": None},
        {"a": None, "b": None},
        None,
    ]


def test_n8_a_struct_key_the_type_does_not_name_is_refused_not_dropped(spy: _ArrowSpy) -> None:
    struct = pa.struct([("a", pa.int64())])
    error = _refused([{"a": 1, "zz_extra": 2}], struct)
    assert "zz_extra" not in str(error)
    assert spy.calls == 0
    _refused([[1]], struct)


def test_n8_a_list_of_struct_is_checked_through_every_level() -> None:
    nested = pa.list_(pa.struct([("a", pa.int64()), ("b", pa.uint32())]))
    assert typed_cells([[{"a": 1, "b": 2}, {"a": None, "b": 3}]], nested).to_pylist() == [
        [{"a": 1, "b": 2}, {"a": None, "b": 3}]
    ]
    _refused([[{"a": 1, "b": -1}]], nested)
    _refused([[{"a": 1.0, "b": 2}]], nested)


def test_n8_declared_non_nullability_is_kept_for_a_present_parent() -> None:
    strict = pa.list_(pa.field("item", pa.int64(), nullable=False))
    assert typed_cells([[1], None], strict).to_pylist() == [[1], None]
    _refused([[1, None]], strict)
    _refused([None], LIST_I64, nullable=False)
    _refused([[1]], pa.struct([pa.field("a", pa.int64(), nullable=False)]))


def test_n8_a_build_never_infers_a_type_for_cells_the_type_could_not_hold(
    spy: _ArrowSpy,
) -> None:
    built = typed_cells([[1, 2]], LIST_I8)
    assert built.type == LIST_I8
    assert spy.calls == 1


@pytest.mark.parametrize(
    "cells",
    [[[_marker()]], [[1.5]], [[2**70]], [{"k": 1}], ["x"]],
    ids=["text_child", "float", "huge", "dict_cell", "text_cell"],
)
def test_n8_a_refusal_is_fixed_text_with_no_chain(cells: list[Any]) -> None:
    error = _refused(cells, LIST_I64)
    shown = "".join(traceback.format_exception(error))
    assert _marker() not in shown
    assert "1.5" not in str(error) and str(2**70) not in str(error)
    assert error.__cause__ is None
    assert error.__context__ is None


def test_n8_an_arrow_failure_on_valid_input_is_refused_without_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = _marker()
    probe = _ArrowSpy(fail=pa.ArrowInvalid(f"cannot convert {marker}"))
    monkeypatch.setattr(typed_module, "pa", probe)
    error = _refused([[1, 2]], LIST_I64)
    assert probe.calls == 1
    assert marker not in str(error)
    assert marker not in "".join(traceback.format_exception(error))
    assert error.__cause__ is None
    assert error.__context__ is None


@pytest.mark.parametrize("failure", [TypeError, ValueError, OverflowError])
def test_n8_every_recognized_build_failure_is_translated(
    failure: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = _marker()
    monkeypatch.setattr(typed_module, "pa", _ArrowSpy(fail=failure(marker)))
    error = _refused([[1]], LIST_I64)
    assert marker not in "".join(traceback.format_exception(error))
    assert error.__context__ is None


def test_n8_a_memory_failure_keeps_its_resource_meaning_and_no_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = _marker()
    monkeypatch.setattr(
        typed_module, "pa", _ArrowSpy(fail=pa.ArrowMemoryError(f"out of memory {marker}"))
    )
    with pytest.raises((MemoryError, pa.ArrowMemoryError)) as caught:
        typed_cells([[1]], LIST_I64)
    assert not isinstance(caught.value, NotRepresentableError)
    assert marker not in "".join(traceback.format_exception(caught.value))
