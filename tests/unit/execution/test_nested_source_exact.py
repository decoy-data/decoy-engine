"""NESTED-SOURCE-EXACT through the run: a nested source with a null integer child keeps every
integer, gated and ungated. Values are synthetic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.unit.execution.test_gated_string_on_numeric import _formula_col, _run_two

BIG = 2**53 + 1
U64_MAX = 2**64 - 1
_PASS = {"name": "g", "strategy": "passthrough"}
_KEEP = {"name": "c", "strategy": "passthrough"}


def _run(tmp_path: Path, values: pa.Array, cols: list[dict[str, Any]]) -> pa.ChunkedArray:
    table = pa.table({"c": values, "g": list(range(1, len(values) + 1))})
    return _run_two(tmp_path, table, [*cols, _PASS]).column("c")


def _gated(formula: str, when: str) -> dict[str, Any]:
    return _formula_col(formula, when)


class TestN1:
    def test_gated_write_keeps_a_retained_large_integer_beside_a_null_child(
        self, tmp_path: Path
    ) -> None:
        values = pa.array([[1, None], [BIG], [3]], pa.list_(pa.int64()))
        out = _run(tmp_path, values, [_gated("[7]", "g == 3")])
        assert (out.type, out.to_pylist()) == (pa.list_(pa.int64()), [[1, None], [BIG], [7]])

    def test_ungated_passthrough_keeps_every_integer(self, tmp_path: Path) -> None:
        values = pa.array([[1, None], [BIG], [3]], pa.list_(pa.int64()))
        out = _run(tmp_path, values, [_KEEP])
        assert (out.type, out.to_pylist()) == (pa.list_(pa.int64()), [[1, None], [BIG], [3]])

    def test_the_selected_row_may_hold_the_null(self, tmp_path: Path) -> None:
        values = pa.array([[BIG], [1, None], [3]], pa.list_(pa.int64()))
        out = _run(tmp_path, values, [_gated("[7]", "g == 3")])
        assert out.to_pylist() == [[BIG], [1, None], [7]]


class TestShapes:
    def test_large_list(self, tmp_path: Path) -> None:
        values = pa.array([[1, None], [BIG], [3]], pa.large_list(pa.int64()))
        out = _run(tmp_path, values, [_gated("[7]", "g == 3")])
        assert out.to_pylist() == [[1, None], [BIG], [7]]

    def test_fixed_size_list(self, tmp_path: Path) -> None:
        values = pa.array([[None], [BIG], [3]], pa.list_(pa.int64(), 1))
        out = _run(tmp_path, values, [_gated("[7]", "g == 3")])
        assert out.to_pylist() == [[None], [BIG], [7]]

    def test_list_of_list(self, tmp_path: Path) -> None:
        values = pa.array([[[1, None]], [[BIG]], [[3]]], pa.list_(pa.list_(pa.int64())))
        out = _run(tmp_path, values, [_gated("[[7]]", "g == 3")])
        assert out.to_pylist() == [[[1, None]], [[BIG]], [[7]]]

    def test_struct_holding_a_list(self, tmp_path: Path) -> None:
        values = pa.array([{"a": [1, None]}, {"a": [BIG]}, {"a": [3]}])
        out = _run(tmp_path, values, [_KEEP])
        assert out.to_pylist() == [{"a": [1, None]}, {"a": [BIG]}, {"a": [3]}]

    def test_unsigned_maximum_beside_a_null_child(self, tmp_path: Path) -> None:
        values = pa.array([[U64_MAX, None], [5], [6]], pa.list_(pa.uint64()))
        out = _run(tmp_path, values, [_KEEP])
        assert (out.type, out.to_pylist()) == (
            pa.list_(pa.uint64()),
            [[U64_MAX, None], [5], [6]],
        )

    @pytest.mark.parametrize("kind", ["null_free", "top_level_null_only"])
    def test_columns_that_were_always_exact_do_not_change(self, tmp_path: Path, kind: str) -> None:
        rows = [[1, 2], [BIG], [3]] if kind == "null_free" else [[1, 2], None, [BIG]]
        out = _run(tmp_path, pa.array(rows, pa.list_(pa.int64())), [_KEEP])
        assert out.to_pylist() == rows
