"""The exact-values leaf: ints and None become one exact column, with no float round trip.

Values are synthetic. No assertion message carries a cell value.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.internal import exact_values
from decoy_engine.internal.exact_values import (
    CellColumn,
    IntRangeError,
    NotRepresentableError,
    _frame,
    column_array,
    exact_int_array,
    frame_values,
    inexact_object_cells,
)

BIG = 2**53 + 1
U64_MAX = 2**64 - 1
I64_MIN = -(2**63)


def _cells(series: pd.Series) -> list[Any]:
    """The cells as Python ints and None, so an exact value is compared exactly."""
    return [None if pd.isna(v) else int(v) for v in series.astype(object)]


class TestIntegers:
    def test_null_free_signed_stays_numpy_int64(self) -> None:
        out = frame_values([1, BIG, I64_MIN])
        assert out.dtype == np.int64
        assert _cells(out) == [1, BIG, I64_MIN]

    @pytest.mark.parametrize(
        "scalar", [np.int8, np.int16, np.int32, np.int64, np.uint8, np.uint16, np.uint32, np.uint64]
    )
    @pytest.mark.parametrize("container", ["list", "object_array", "object_series"])
    def test_numpy_scalar_width_is_kept_when_null_free(self, scalar: Any, container: str) -> None:
        cells = [scalar(1), scalar(2)]
        source: Any = cells
        if container != "list":
            buffer = np.empty(2, dtype=object)
            buffer[:] = cells
            source = buffer if container == "object_array" else pd.Series(buffer, dtype=object)
        out = frame_values(source)
        assert out.dtype == np.dtype(scalar)
        assert out.tolist() == [1, 2]

    def test_null_free_unsigned_beyond_int64_is_uint64(self) -> None:
        out = frame_values([2**63 + 5, 3])
        assert out.dtype == np.uint64
        assert _cells(out) == [2**63 + 5, 3]

    def test_a_null_keeps_the_big_integer_exact(self) -> None:
        out = frame_values([BIG, None, 7])
        assert out.dtype == pd.Int64Dtype()
        assert _cells(out) == [BIG, None, 7]

    def test_uint64_max_beside_none_is_unsigned(self) -> None:
        out = frame_values([U64_MAX, None])
        assert out.dtype == pd.UInt64Dtype()
        assert _cells(out) == [U64_MAX, None]

    def test_signed_minimum_beside_none(self) -> None:
        out = frame_values([I64_MIN, None])
        assert out.dtype == pd.Int64Dtype()
        assert _cells(out) == [I64_MIN, None]

    def test_numpy_scalars_keep_their_exact_value(self) -> None:
        out = frame_values([np.uint64(U64_MAX), None])
        assert _cells(out) == [U64_MAX, None]

    @pytest.mark.parametrize(
        "values",
        [[-1, U64_MAX], [-1, 2**63, None], [2**64], [2**64, None], [I64_MIN - 1, 3]],
        ids=["neg_and_u64max", "neg_and_u64_null", "above_u64", "above_u64_null", "below_i64"],
    )
    def test_no_shared_domain_keeps_the_original_cells(self, values: list[Any]) -> None:
        out = frame_values(values)
        assert out.dtype == object
        assert [v for v in out.tolist()] == values
        assert inexact_object_cells(out.tolist())

    def test_all_null_and_empty_keep_pandas_shape(self) -> None:
        assert frame_values([None, None]).dtype == object
        empty = frame_values([])
        assert len(empty) == 0 and empty.dtype == np.float64


class TestMixedNumbers:
    @pytest.mark.parametrize("values", [[BIG, 0.5], [0.5, BIG], [2**63 + 5, 1.5, None]])
    def test_inexact_mixture_keeps_cells_in_either_order(self, values: list[Any]) -> None:
        out = frame_values(values)
        assert out.dtype == object
        assert out.tolist() == values
        assert inexact_object_cells(out.tolist())

    def test_exactly_representable_mixture_is_a_float_column(self) -> None:
        out = frame_values([3, 0.5, None, 2**53])
        assert out.dtype == np.float64
        assert out.iloc[0] == 3.0 and pd.isna(out.iloc[2]) and out.iloc[3] == 2.0**53
        assert not inexact_object_cells([3, 0.5, None, 2**53])

    def test_a_huge_int_that_overflows_float_is_inexact(self) -> None:
        out = frame_values([10**400, 0.5])
        assert out.dtype == object


class TestOtherKinds:
    def test_bool_is_not_an_integer(self) -> None:
        assert frame_values([True, False]).dtype == bool
        assert frame_values([True, None]).dtype == object

    def test_numpy_bool_is_not_an_integer(self) -> None:
        assert frame_values([np.bool_(True), np.bool_(False)]).dtype == bool

    def test_strings_stay_object_cells(self) -> None:
        assert frame_values(["a", None, "b"]).tolist() == ["a", None, "b"]

    def test_bool_beside_int_is_left_to_pandas(self) -> None:
        out = frame_values([True, 2])
        assert out.tolist() == [True, 2]

    def test_nested_values_occupy_one_slot_each(self) -> None:
        out = frame_values([[1, 2], [3, 4]])
        assert len(out) == 2 and out.dtype == object
        assert out.tolist() == [[1, 2], [3, 4]]

    def test_floats_stay_float64(self) -> None:
        assert frame_values([1.5, None]).dtype == np.float64


class TestTypedInput:
    def test_typed_ndarray_passes_through_without_a_copy(self) -> None:
        raw = np.arange(5, dtype=np.int64)
        out = frame_values(raw)
        assert np.shares_memory(out.to_numpy(), raw)

    def test_typed_series_keeps_index_and_name(self) -> None:
        src = pd.Series([1, 2, 3], index=[5, 5, 9], name="n", dtype="Int64")
        out = frame_values(src)
        assert out.index.tolist() == [5, 5, 9] and out.name == "n"
        assert out.dtype == pd.Int64Dtype()

    def test_typed_input_is_not_scanned(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(*_a: Any, **_k: Any) -> str:
            raise AssertionError("typed data was scanned")

        monkeypatch.setattr(_frame, "infer_dtype", boom)
        frame_values(np.arange(3, dtype=np.int64))
        frame_values(pd.Series([1, None], dtype="Int64"))

    def test_text_led_cells_skip_the_classifying_pass(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_a: Any, **_k: Any) -> str:
            raise AssertionError("text cells were classified")

        monkeypatch.setattr(pd.api.types, "infer_dtype", boom)
        monkeypatch.setattr(_frame, "infer_dtype", boom)
        out = frame_values(["a", BIG, None, 2**64])
        assert out.dtype == object and out.tolist() == ["a", BIG, None, 2**64]

    def test_object_series_is_a_sequence_of_original_cells(self) -> None:
        src = pd.Series([BIG, None], dtype=object, index=[7, 7])
        out = frame_values(src)
        assert out.dtype == pd.Int64Dtype()
        assert _cells(out) == [BIG, None]
        assert out.index.tolist() == [7, 7]

    def test_list_input_gets_a_default_index(self) -> None:
        assert frame_values([1, 2]).index.equals(pd.RangeIndex(2))


class TestDeclared:
    def test_declared_width_is_honoured_with_nulls(self) -> None:
        out = frame_values([1, None], declared=pa.int8())
        assert out.dtype == pd.Int8Dtype()

    def test_declared_unsigned(self) -> None:
        out = frame_values([U64_MAX, None], declared=pa.uint64())
        assert out.dtype == pd.UInt64Dtype() and _cells(out) == [U64_MAX, None]

    def test_declared_all_null_has_the_declared_type(self) -> None:
        assert frame_values([None, None], declared=pa.int32()).dtype == pd.Int32Dtype()

    @pytest.mark.parametrize("values", [[300], [-1], [1.5], ["x"], [True]])
    def test_incompatible_cells_are_refused_not_inferred(self, values: list[Any]) -> None:
        with pytest.raises(NotRepresentableError) as exc:
            frame_values(values, declared=pa.uint8() if values == [-1] else pa.int8())
        assert exc.value.__cause__ is None
        assert str(values[0]) not in str(exc.value)


class TestExactIntArray:
    def test_picks_unsigned_only_when_a_value_needs_it(self) -> None:
        assert exact_int_array([1, None]).dtype == pd.Int64Dtype()
        assert exact_int_array([2**63, None]).dtype == pd.UInt64Dtype()

    @pytest.mark.parametrize(
        ("values", "reason"),
        [
            ([2**64], "above_uint64"),
            ([I64_MIN - 1], "below_int64"),
            ([-1, 2**63], "no_shared_domain"),
        ],
    )
    def test_out_of_range_names_a_reason_without_the_value(
        self, values: list[int], reason: str
    ) -> None:
        with pytest.raises(IntRangeError) as exc:
            exact_int_array(values)
        assert exc.value.reason == reason
        assert not any(str(v) in str(exc.value) for v in values)
        assert exc.value.__cause__ is None and exc.value.__context__ is None


def _collected(values: list[Any]) -> pd.Series:
    column = CellColumn()
    for v in values:
        column.append(v)
    return column.series()


class TestCellColumn:
    @pytest.mark.parametrize(
        "values",
        [
            [1, BIG, 3],
            [2**63 + 5, 1],
            [-1, U64_MAX],
            [BIG, None],
            [1.5, 2.5],
            [1.5, None],
            ["a", "b"],
            ["a", None],
            [BIG, 0.5],
            [3, 0.5, None],
            [True, False],
            [True, 2],
            [np.uint64(U64_MAX), None],
            [[1], [2]],
            [None, None],
            [],
        ],
    )
    def test_same_column_as_frame_values(self, values: list[Any]) -> None:
        got, want = _collected(values), frame_values(values)
        pd.testing.assert_series_equal(got, want, check_exact=True)
        assert [type(v) for v in got.astype(object)] == [type(v) for v in want.astype(object)]

    @pytest.mark.parametrize("values", [[1, BIG], ["a", "b"], [1.5, 2.5]])
    def test_a_single_kind_column_is_not_scanned_again(
        self, values: list[Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(*_a: Any, **_k: Any) -> str:
            raise AssertionError("cells were classified a second time")

        monkeypatch.setattr(_frame, "infer_dtype", boom)
        monkeypatch.setattr(_frame, "frame_values", boom)
        assert len(_collected(values)) == 2

    def test_out_of_domain_ints_keep_their_cells(self) -> None:
        out = _collected([-1, U64_MAX])
        assert out.dtype == object and out.tolist() == [-1, U64_MAX]

    def test_inexact_mixture_keeps_its_cells(self) -> None:
        assert _collected([BIG, 0.5]).tolist() == [BIG, 0.5]


def test_column_array_keeps_the_numpy_buffer_and_the_extension_array() -> None:
    raw = np.arange(4, dtype=np.int64)
    assert np.shares_memory(column_array(frame_values(raw)), raw)
    nullable = column_array(frame_values([BIG, None]))
    assert nullable.dtype == pd.Int64Dtype() and nullable[0] == BIG


def test_public_surface() -> None:
    assert set(exact_values.__all__) == {
        "BoundSyntaxError",
        "CellColumn",
        "Float32Text",
        "Float64Text",
        "IntRangeError",
        "NotRepresentableError",
        "bounds_inverted",
        "clip_exact",
        "column_array",
        "contains",
        "divide",
        "evaluator_scalar",
        "exact_bound",
        "exact_nested_cells",
        "exact_int_array",
        "float_edge",
        "frame_values",
        "generated_column",
        "inexact_object_cells",
        "is_integer_cell",
        "keep_width",
        "keeps_proven_type",
        "labels_keep_integers",
        "parse_bound",
        "pool_picks",
        "produced_array",
        "result_text",
        "strip_text",
        "table_to_pandas_exact",
        "typed_cells",
    }


def test_labels_keep_integers_compares_each_result_with_its_own_label() -> None:
    big = 2**53 + 1
    assert exact_values.labels_keep_integers([7, 0.5], [7.0, 0.5])
    assert not exact_values.labels_keep_integers([big, 0.5], [float(big), 0.5])
    assert not exact_values.labels_keep_integers([np.int64(big), 0.5], [float(big), 0.5])
    # An exact integer label elsewhere does not excuse a rounded one at its own position.
    assert not exact_values.labels_keep_integers([big, 1], [float(big), 1.0])
    assert exact_values.labels_keep_integers([True, "x"], [1.0, "x"])
    assert not exact_values.labels_keep_integers([1, 2], [1.0])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (7, True),
        (np.int64(7), True),
        (np.uint64(2**64 - 1), True),
        (True, False),
        (np.bool_(True), False),
        (np.timedelta64(7, "s"), False),
        (7.0, False),
    ],
)
def test_is_integer_cell_counts_only_integer_kinds(value: object, expected: bool) -> None:
    assert exact_values.is_integer_cell(value) is expected
