"""NESTED-SOURCE-EXACT at the read: a nested integer column with a null leaf stays exact.

`to_pandas` turns a `list<int64>` child array that holds a null into `float64` for every cell, which
rounds each integer above 2**53. The selector names those columns, `exact_nested_cells` rebuilds
them, and `table_to_pandas_exact_ints` rereads only the named ones. Values are synthetic.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.internal import pandas_compat
from decoy_engine.internal.arrow_widening import exact_nested_int_targets
from decoy_engine.internal.exact_values import exact_nested_cells
from decoy_engine.internal.pandas_compat import arrow_to_series, table_to_pandas_exact_ints

BIG = 2**53 + 1
U64_MAX = 2**64 - 1

LIST = pa.list_(pa.int64())


def _refuse(_column: str | None) -> Any:
    raise AssertionError("unrepresentable")


def _read(table: pa.Table) -> Any:
    return table_to_pandas_exact_ints(table, [], on_unrepresentable=_refuse)


def _cells(column: pa.Array | pa.ChunkedArray) -> Any:
    return exact_nested_cells(column, arrow_to_series, _refuse)


def _selected(column: pa.Array) -> list[str]:
    return exact_nested_int_targets(pa.table({"c": column}))


def _py(cell: Any) -> Any:
    """A cell as plain Python, so an exact integer is compared exactly."""
    if isinstance(cell, np.ndarray):
        return [_py(v) for v in cell.tolist()]
    if isinstance(cell, dict):
        return {k: _py(v) for k, v in cell.items()}
    if isinstance(cell, list):
        return [_py(v) for v in cell]
    if isinstance(cell, tuple):
        return tuple(_py(v) for v in cell)
    return cell


NESTED_WITH_NULL_LEAF: list[tuple[str, pa.Array, list[Any]]] = [
    ("list", pa.array([[1, None], [BIG], None], LIST), [[1, None], [BIG], None]),
    (
        "large_list",
        pa.array([[1, None], [BIG]], pa.large_list(pa.int64())),
        [[1, None], [BIG]],
    ),
    (
        "fixed_size_list",
        pa.array([[1, None], [BIG, 2]], pa.list_(pa.int64(), 2)),
        [[1, None], [BIG, 2]],
    ),
    (
        "list_of_list",
        pa.array([[[1, None], [BIG]], [[3]]], pa.list_(LIST)),
        [[[1, None], [BIG]], [[3]]],
    ),
    (
        "struct_with_list",
        pa.array([{"a": [1, None], "b": 5}, {"a": [BIG], "b": None}]),
        [{"a": [1, None], "b": 5}, {"a": [BIG], "b": None}],
    ),
    (
        "list_of_struct_with_int",
        pa.array([[{"a": 1}, {"a": None}], [{"a": BIG}]]),
        [[{"a": 1}, {"a": None}], [{"a": BIG}]],
    ),
    (
        "uint64",
        pa.array([[U64_MAX, None], [5]], pa.list_(pa.uint64())),
        [[U64_MAX, None], [5]],
    ),
    (
        "map_of_list",
        pa.array([[("k", [BIG, None])], [("j", [2])]], pa.map_(pa.string(), LIST)),
        [[("k", [BIG, None])], [("j", [2])]],
    ),
]


class TestSelector:
    @pytest.mark.parametrize(("name", "column", "want"), NESTED_WITH_NULL_LEAF)
    def test_a_nested_integer_with_a_null_leaf_is_selected(
        self, name: str, column: pa.Array, want: list[Any]
    ) -> None:
        assert _selected(column) == ["c"], name

    def test_a_list_under_a_struct_is_selected(self) -> None:
        # The struct sits above the list, so the null leaf is two levels down.
        column = pa.array([{"a": {"b": [1, None]}}, {"a": {"b": [BIG]}}])
        assert _selected(column) == ["c"]

    def test_a_null_free_column_is_not_selected(self) -> None:
        assert _selected(pa.array([[1, 2], [BIG]], LIST)) == []

    def test_a_column_whose_only_null_is_a_top_level_cell_is_not_selected(self) -> None:
        assert _selected(pa.array([[1, 2], None, [BIG]], LIST)) == []

    def test_a_null_beside_a_list_not_a_leaf_in_it_is_not_selected(self) -> None:
        assert _selected(pa.array([[[1], None], [[2]]], pa.list_(LIST))) == []

    def test_a_non_integer_leaf_is_not_selected(self) -> None:
        assert _selected(pa.array([[1.5, None]], pa.list_(pa.float64()))) == []
        assert _selected(pa.array([["a", None]], pa.list_(pa.string()))) == []

    def test_an_integer_leaf_with_no_list_above_is_not_selected(self) -> None:
        assert _selected(pa.array([{"a": 1}, {"a": None}])) == []

    def test_a_scalar_integer_column_is_not_selected(self) -> None:
        assert _selected(pa.array([1, None], pa.int64())) == []

    def test_a_sliced_column_counts_only_its_own_rows(self) -> None:
        whole = pa.array([[1, None], [2], [3]], LIST)
        assert _selected(whole.slice(1)) == []
        assert _selected(whole.slice(0, 1)) == ["c"]

    def test_a_chunked_column_is_selected_when_any_chunk_holds_a_null_leaf(self) -> None:
        table = pa.table(
            {"c": pa.chunked_array([pa.array([[1]], LIST), pa.array([[None, 2]], LIST)])}
        )
        assert exact_nested_int_targets(table) == ["c"]


class TestCells:
    @pytest.mark.parametrize(("name", "column", "want"), NESTED_WITH_NULL_LEAF)
    def test_cells_keep_every_integer_exact(
        self, name: str, column: pa.Array, want: list[Any]
    ) -> None:
        cells = _cells(column)
        assert _py(list(cells)) == want, name

    def test_a_cell_with_a_null_leaf_is_an_object_array_of_python_ints(self) -> None:
        cell = _cells(pa.array([[1, None], [BIG]], LIST))[0]
        assert cell.dtype == object
        assert [type(v) for v in cell] == [int, type(None)]

    def test_a_cell_with_no_null_keeps_the_integer_dtype(self) -> None:
        cells = _cells(pa.array([[1, None], [BIG]], LIST))
        assert cells[1].dtype == np.int64
        assert cells[1].tolist() == [BIG]

    def test_an_unsigned_cell_keeps_uint64(self) -> None:
        cells = _cells(pa.array([[U64_MAX, None], [U64_MAX]], pa.list_(pa.uint64())))
        assert cells[0].tolist() == [U64_MAX, None]
        assert cells[1].dtype == np.uint64
        assert cells[1].tolist() == [U64_MAX]

    def test_a_null_cell_is_none(self) -> None:
        assert _cells(pa.array([None, [1, None]], LIST))[0] is None

    def test_a_sliced_array_reads_its_own_rows(self) -> None:
        whole = pa.array([[7, None], [1, None], [BIG]], LIST)
        assert _py(list(_cells(whole.slice(1)))) == [[1, None], [BIG]]

    def test_a_chunked_array_reads_every_chunk(self) -> None:
        chunked = pa.chunked_array([pa.array([[1, None]], LIST), pa.array([[BIG]], LIST)])
        assert _py(list(_cells(chunked))) == [[1, None], [BIG]]

    def test_a_null_free_column_equals_the_pyarrow_default_cell_for_cell(self) -> None:
        column = pa.array([[1, 2], None, [BIG], []], LIST)
        mine = _cells(column)
        default = np.asarray(column.to_pandas(), dtype=object)
        assert len(mine) == len(default)
        for got, want in zip(mine, default, strict=True):
            if want is None:
                assert got is None
                continue
            assert got.dtype == want.dtype
            assert got.tolist() == want.tolist()

    def test_cells_are_writable_and_independent(self) -> None:
        cells = _cells(pa.array([[1, 2, None], [3, 4]], LIST))
        cells[1][0] = 99
        assert _py(list(cells)) == [[1, 2, None], [99, 4]]


class TestRead:
    def test_the_frame_cell_holds_the_exact_integer(self) -> None:
        table = pa.table({"c": pa.array([[1, None], [BIG], [3]], LIST)})
        frame = _read(table)
        assert _py(frame["c"].tolist()) == [[1, None], [BIG], [3]]

    def test_the_default_conversion_rounds_the_same_column(self) -> None:
        # The premise: without the reread the large integer is a float.
        table = pa.table({"c": pa.array([[1, None], [BIG]], LIST)})
        assert float(BIG) != BIG
        assert table.to_pandas()["c"].iloc[1].dtype == np.float64

    def test_a_struct_holding_a_list_is_exact(self) -> None:
        table = pa.table({"c": pa.array([{"a": [1, None]}, {"a": [BIG]}])})
        assert _py(_read(table)["c"].tolist()) == [{"a": [1, None]}, {"a": [BIG]}]

    def test_other_columns_are_read_as_before(self) -> None:
        table = pa.table(
            {"c": pa.array([[1, None]], LIST), "x": pa.array([1.5]), "s": pa.array(["a"])}
        )
        frame = _read(table)
        assert frame["x"].tolist() == [1.5]
        assert frame["s"].tolist() == ["a"]

    def test_a_null_free_column_is_never_reread(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[Any] = []
        monkeypatch.setattr(
            pandas_compat, "exact_nested_cells", lambda col, *_a: calls.append(col) or None
        )
        _read(pa.table({"c": pa.array([[1, 2], [BIG]], LIST)}))
        assert calls == []

    def test_a_column_whose_only_null_is_a_top_level_cell_is_never_reread(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[Any] = []
        monkeypatch.setattr(
            pandas_compat, "exact_nested_cells", lambda col, *_a: calls.append(col) or None
        )
        _read(pa.table({"c": pa.array([[1], None, [BIG]], LIST)}))
        assert calls == []

    def test_a_flagged_column_is_reread_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[Any] = []
        real = pandas_compat.exact_nested_cells

        def spy(col: Any, *rest: Any) -> Any:
            calls.append(col)
            return real(col, *rest)

        monkeypatch.setattr(pandas_compat, "exact_nested_cells", spy)
        _read(pa.table({"c": pa.array([[1, None]], LIST), "d": pa.array([[1]], LIST)}))
        assert len(calls) == 1

    def test_a_non_default_index_assigns_by_position(self) -> None:
        table = pa.table({"c": pa.array([[1, None], [BIG]], LIST)})
        frame = _read(table)
        assert _py(frame["c"].tolist()) == [[1, None], [BIG]]
        assert list(frame.index) == [0, 1]
