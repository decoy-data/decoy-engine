"""Whole numbers in `derive` and `filter` have the result that Python integers give, for every
integer type, with and without an empty cell, or the run is refused."""

from __future__ import annotations

import operator
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine import run_pipeline
from decoy_engine.execution._transforms import TransformError
from decoy_engine.execution._transforms_table import apply_table_transforms

INTEGERS = {
    pa.int8(): (-(2**7), 2**7 - 1),
    pa.int16(): (-(2**15), 2**15 - 1),
    pa.int32(): (-(2**31), 2**31 - 1),
    pa.int64(): (-(2**63), 2**63 - 1),
    pa.uint8(): (0, 2**8 - 1),
    pa.uint16(): (0, 2**16 - 1),
    pa.uint32(): (0, 2**32 - 1),
    pa.uint64(): (0, 2**64 - 1),
}


def _run(op: dict[str, Any], **columns: Any) -> pa.Table:
    """The transform as a run applies it, without the rest of the pipeline."""
    rules = [{"name": n, "strategy": "passthrough"} for n in columns]
    config = {"tables": [{"name": "t", "transforms": [op], "columns": rules}]}
    return apply_table_transforms(config, "t", pa.table(columns))


def _pipeline(op: dict[str, Any], **columns: Any) -> pa.Table:
    table = pa.table(columns)
    names = [*columns, *([op["column"]] if op["op"] == "derive" else [])]
    rules = [{"name": n, "strategy": "passthrough"} for n in names]
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "t.parquet"
        pq.write_table(table, path)
        config = {
            "version": 2,
            "global_settings": {"seed": 7},
            "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
            "tables": [{"name": "t", "transforms": [op], "columns": rules}],
            "targets": {"t": {"type": "file", "format": "parquet", "path": f"{folder}/o.parquet"}},
        }
        return run_pipeline(config, {"t": table}, engine_version="0.1.0").outputs["t"]


def _derive(expression: str, **columns: Any) -> pa.ChunkedArray:
    op = {"op": "derive", "column": "made", "expression": expression}
    return _run(op, **columns).column("made")


def _kept(expression: str, **columns: Any) -> list[Any]:
    return _run({"op": "filter", "expression": expression}, **columns).column("v").to_pylist()


@pytest.mark.parametrize("empty", [[], [None]], ids=["full", "empty_cell"])
@pytest.mark.parametrize("kind", list(INTEGERS), ids=str)
def test_the_edge_of_each_type_does_not_wrap(kind: pa.DataType, empty: list[None]) -> None:
    low, high = INTEGERS[kind]
    cells = [low, 1, high, *empty]
    column = pa.array(cells, kind)
    down = _derive("v - 1", v=column) if low > -(2**63) and high < 2**64 - 1 else None
    if down is not None:
        assert down.to_pylist() == [None if x is None else x - 1 for x in cells]
    assert _kept("v > 1", v=column) == [high]
    assert _kept("v >= 1", v=column) == [1, high]
    if high < 2**63 - 1:
        made = _derive("v * 100 + 1", v=column)
        assert made.type == pa.int64()
        assert made.to_pylist() == [None if x is None else x * 100 + 1 for x in cells]
        assert _kept(f"v * 100 > {high}", v=column)[-1] == high


@pytest.mark.parametrize(
    ("expression", "cells", "kind"),
    [
        ("v * 4", [2**62, 1], pa.int64()),
        ("v + 1", [2**63 - 1, -2], pa.int64()),
        ("v * 2", [2**63], pa.uint64()),
        ("v - 1", [2**64 - 1, 0], pa.uint64()),
        ("-v", [-(2**63), 2], pa.int64()),
        ("v ** 9", [2**20], pa.int32()),
        ("v ** 1000000", [3], pa.int8()),
    ],
)
@pytest.mark.parametrize("empty", [[], [None]], ids=["full", "empty_cell"])
def test_a_result_that_fits_no_type_is_refused(
    expression: str, cells: list[int], kind: pa.DataType, empty: list[None]
) -> None:
    with pytest.raises(TransformError) as info:
        _derive(expression, v=pa.array([*cells, *empty], kind))
    assert info.value.code == "derive_expression_error"
    with pytest.raises(TransformError) as info:
        _kept(f"{expression} > 5", v=pa.array([*cells, *empty], kind))
    assert info.value.code == "filter_expression_error"


def test_a_step_may_leave_64_bits_when_the_result_fits() -> None:
    column = pa.array([2**62, 5, None], pa.int64())
    assert _derive("v * 8 // 16", v=column).to_pylist() == [2**61, 2, None]
    assert _derive("(v * 8) % 7", v=column).to_pylist() == [2**65 % 7, 5, None]


def test_unsigned_numbers_above_int64() -> None:
    column = pa.array([2**63, 2**63 + 1, None], pa.uint64())
    made = _derive("v + 1", v=column)
    assert made.type == pa.uint64() and made.to_pylist() == [2**63 + 1, 2**63 + 2, None]
    assert _derive("v - 9223372036854775808", v=column).to_pylist() == [0, 1, None]
    assert _kept("v == 9223372036854775809", v=column) == [2**63 + 1]
    assert _kept("v > w", v=column, w=pa.array([1, 2**63 + 1, 1], pa.uint64())) == [2**63]


def test_results_on_both_sides_of_the_int64_limit_stay_exact() -> None:
    cells = [2**63 - 1, 2**63 - 2, 2**53, 1]
    for column in (pa.array(cells, pa.int64()), pa.array([*cells, None], pa.int64())):
        made = _derive("v + 1", v=column)
        assert made.type == pa.uint64()
        assert made.to_pylist()[:4] == [x + 1 for x in cells]


def test_a_signed_column_against_an_unsigned_one() -> None:
    signed = pa.array([2**63 - 1, -1, 2**53 + 1], pa.int64())
    for empty in ([], [None]):
        v = pa.concat_arrays([signed, pa.array(empty, pa.int64())])
        w = pa.array([2**63, 2**64 - 1, 2**53, *empty], pa.uint64())
        assert _kept("v > w", v=v, w=w) == [2**53 + 1]
        assert _kept("v < w", v=v, w=w) == [2**63 - 1, -1]
        assert _kept("v == w", v=v, w=w) == []


@pytest.mark.parametrize("empty", [[], [None]], ids=["full", "empty_cell"])
@pytest.mark.parametrize("kind", [pa.int8(), pa.int64()], ids=str)
def test_division_remainder_and_power(kind: pa.DataType, empty: list[None]) -> None:
    v, w = pa.array([-7, 7, *empty], kind), pa.array([2, 3, *empty], kind)
    for expression, wanted in {
        "v // w": [-4, 2],
        "v % w": [1, 1],
        "7 // w": [3, 2],
        "v ** w": [49, 343],
        "2 ** w": [4, 8],
    }.items():
        made = _derive(expression, v=v, w=w)
        assert made.type == pa.int64()
        assert made.to_pylist() == [*wanted, *empty], expression
    assert _derive("2 ** -1 * v", v=v).to_pylist() == [-3.5, 3.5, *empty]


@pytest.mark.parametrize("empty", [[], [None]], ids=["full", "empty_cell"])
def test_a_whole_number_to_a_negative_power_is_refused(empty: list[None]) -> None:
    v, w = pa.array([2, 4, *empty], pa.int64()), pa.array([1, -1, *empty], pa.int64())
    for expression in ("v ** w", "v ** -1"):
        with pytest.raises(TransformError):
            _derive(expression, v=v, w=w)
        with pytest.raises(TransformError):
            _kept(f"{expression} >= 0", v=v, w=w)


def test_a_remainder_near_the_int64_limit() -> None:
    v = pa.array([1, 5], pa.int64())
    assert _derive("v % 9223372036854775807", v=v).to_pylist() == [1, 5]
    big = pa.array([3**39, 3], pa.int64())
    assert _derive("3 ** v", v=pa.array([39, 1], pa.int8())).to_pylist() == big.to_pylist()


def test_a_calculated_unsigned_number_is_compared_as_one() -> None:
    v = pa.array([2**63, 1], pa.uint64())
    assert _kept("v + 1 > 5", v=v) == [2**63]


def test_a_column_that_is_only_copied_keeps_its_type() -> None:
    made = _derive("v", v=pa.array([1, 255, None], pa.uint8()))
    assert made.type == pa.uint8() and made.to_pylist() == [1, 255, None]


def test_a_part_beside_a_float_does_not_wrap() -> None:
    column, half = pa.array([30_000_000, None], pa.int32()), pa.array([0.5, 0.5])
    assert _derive("v * 100 + h", v=column, h=half).to_pylist() == [3e9 + 0.5, None]
    assert _derive("v * 100 / 4", v=column, h=half).to_pylist() == [7.5e8, None]


def test_a_whole_number_beside_a_decimal_column_is_refused() -> None:
    half = pa.array([Decimal("0.50"), Decimal("1.25")], pa.decimal128(5, 2))
    with pytest.raises(TransformError) as info:
        _derive("v * 100 + h", v=pa.array([30_000_000, 1], pa.int32()), h=half)
    assert info.value.code == "derive_expression_error"


@pytest.mark.parametrize("empty", [[], [None]], ids=["full", "empty_cell"])
@pytest.mark.parametrize(
    ("cells", "kind"), [([1, 2], pa.int8()), ([2**62, 1], pa.int64())], ids=["small", "large"]
)
@pytest.mark.parametrize("expression", ["v // 0", "v % 0", "v * 4 // 0", "v // w", "v // w + u"])
def test_a_division_by_zero_is_refused(
    expression: str, cells: list[int], kind: pa.DataType, empty: list[None]
) -> None:
    v = pa.array([*cells, *empty], kind)
    w = pa.array([1, 0, *empty], kind)
    u = pa.array([1, None, *empty], kind)
    with pytest.raises(TransformError) as info:
        _derive(expression, v=v, w=w, u=u)
    assert info.value.code == "derive_expression_error"
    with pytest.raises(TransformError) as info:
        _kept(f"{expression} > 5", v=v, w=w, u=u)
    assert info.value.code == "filter_expression_error"


def test_a_zero_beside_an_empty_cell_divides_nothing() -> None:
    for number in (7, 2**63 - 1):
        v, w = pa.array([number, None], pa.int64()), pa.array([2, 0], pa.int64())
        assert _derive("v // w", v=v, w=w).to_pylist() == [number // 2, None]
        assert _derive("v % w", v=v, w=w).to_pylist() == [1, None]


@pytest.mark.parametrize(
    ("expression", "cells", "wanted"),
    [
        ("v.fillna(0) + 1", [2**63 - 1, None], [2**63, 1]),
        ("v.abs() + 1", [-(2**63 - 1), None], [2**63, None]),
        ("v.max() + v", [2**62, None], [2**63, None]),
        ("v + True", [2**63 - 1, None], [2**63, None]),
        ("v + b", [2**63 - 1, None], [2**63, None]),
        ("(v > 1) + v", [2**63 - 1, None], [2**63, None]),
        ("v.isna() + v", [2**63 - 1, None], [2**63 - 1, None]),
        ("-v.fillna(0)", [5, None], [-5, 0]),
        ("+v", [5, None], [5, None]),
    ],
)
def test_the_value_of_an_operand_decides_not_its_form(
    expression: str, cells: list[Any], wanted: list[Any]
) -> None:
    made = _derive(expression, v=pa.array(cells, pa.int64()), b=pa.array([True, False]))
    assert made.to_pylist() == wanted
    small = _derive(expression, v=pa.array([127, None], pa.int8()), b=pa.array([True, False]))
    assert small.type == pa.int64()


# 2**53 + 1 is the first whole number that a float cannot hold.
_WIDE = pa.array([2**53, 2**53 + 1, 2**53 + 2, None], pa.int64())


@pytest.mark.parametrize(
    ("condition", "rows"),
    [
        ("v + 0 == 9007199254740992.0", [0]),
        ("v + 1 == 9007199254740993", [0]),
        ("v + 1 > 9007199254740993", [1, 2]),
        ("9007199254740993 < v + 1", [1, 2]),
        ("v + 1 != 9007199254740993", [1, 2, 3]),
        ("v + 1 in [9007199254740993, 5]", [0]),
        ("v + 1 not in [9007199254740993]", [1, 2, 3]),
        ("v + 1 == [9007199254740993]", [0]),
        ("v.fillna(0) == 9007199254740993", [1]),
        ("v.fillna(0) >= 9007199254740993", [1, 2]),
        ("v.abs() <= 9007199254740992.0", [0]),
        ("-v == -9007199254740993", [1]),
        ("v * 2 >= 18014398509481986", [1, 2]),
        ("v * 2 == 18014398509481984.0", [0]),
        ("v.max() + 1 == 9007199254740995", [0, 1, 2, 3]),
    ],
)
def test_a_calculated_whole_number_compares_exactly(condition: str, rows: list[int]) -> None:
    cells = _WIDE.to_pylist()
    assert _kept(condition, v=_WIDE) == [cells[row] for row in rows]


@pytest.mark.parametrize("blank", [[], [None]], ids=["full", "empty_cell"])
def test_an_encoded_column_and_a_truth_value_with_a_blank_calculate(blank: list[None]) -> None:
    cells = [6, 9, *blank]
    columns = {
        "v": pa.array(cells, pa.uint8()).dictionary_encode(),
        "b": pa.array([True, False, *blank], pa.bool_()),
        "w": pa.array([2**62, 2**62, *blank], pa.int64()),
    }
    assert _derive("v // 2", **columns).to_pylist() == [3, 4, *blank]
    assert _derive("v * 100", **columns).to_pylist() == [600, 900, *blank]
    assert _derive("v + b", **columns).to_pylist() == [7, 9, *blank]
    assert _derive("w * 2 + b", **columns).to_pylist() == [2**63 + 1, 2**63, *blank]
    assert _kept("v % 2 == 0", **columns) == [6]
    assert _kept("v > 7", **columns) == [9]
    copied = _derive("v", **columns)
    assert pa.types.is_dictionary(copied.type) and copied.to_pylist() == cells


def test_an_encoded_number_past_2_to_the_53_with_a_blank_keeps_each_unit() -> None:
    cells = [2**53 + 1, 2**54, None]
    v = pa.array(cells, pa.int64()).dictionary_encode()
    assert _derive("v + 0", v=v).to_pylist() == cells
    assert _kept("v == 9007199254740993", v=v) == [2**53 + 1]


def test_a_yes_no_column_of_blanks_only_gives_blanks() -> None:
    result = _derive("v + b", v=pa.array([7], pa.int64()), b=pa.array([None], pa.bool_()))
    assert result.type == pa.int64() and result.to_pylist() == [None]


def test_a_negated_part_is_an_operand() -> None:
    v = pa.array([2**63 - 1, 1, None], pa.int64())
    assert _derive("~v.fillna(0)", v=v).to_pylist() == [-(2**63), -2, -1]
    assert _derive("(~(v > 1)) + v.fillna(1)", v=v).to_pylist() == [2**63 - 1, 2, 2]
    assert _kept("not v > 1", v=v) == [1, None]
    assert _kept("~(v > 1)", v=v) == [1, None]


def test_a_calculated_operand_that_fits_no_type_is_refused() -> None:
    v = pa.array([2**63 - 1, None], pa.int64())
    for expression in ("v.fillna(0) * 3", "v.max() * 3", "-(v.max()) - 2"):
        with pytest.raises(TransformError):
            _derive(expression, v=v)


def test_a_power_of_small_numbers_is_calculated_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Python integers are for a range that can leave 64 bits."""

    def refuse(*_: Any) -> None:
        raise AssertionError("a small range went through Python integers")

    monkeypatch.setattr("decoy_engine.expressions._integer_steps._check_powers", refuse)
    v = pa.array([-3000, 3, None], pa.int32())
    assert _derive("v ** 2 + 1", v=v).to_pylist() == [9_000_001, 10, None]


_STEP = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "//": operator.floordiv,
    "%": operator.mod,
}


@settings(max_examples=300, deadline=None)
@given(data=st.data())
def test_the_result_is_that_of_python_integers(data: st.DataObject) -> None:
    kinds = st.sampled_from(list(INTEGERS))
    size = data.draw(st.integers(1, 4))

    def column() -> pa.Array:
        kind = data.draw(kinds)
        low, high = INTEGERS[kind]
        near = st.one_of(
            st.integers(low, high),
            st.sampled_from([low, high, high // 2, high // 2 + 1, high - 1, 0, 1]),
            st.none(),
        )
        return pa.array(data.draw(st.lists(near, min_size=size, max_size=size)), kind)

    v, w = column(), column()
    signs = st.sampled_from(list(_STEP))
    first, second = data.draw(signs), data.draw(signs)
    number = data.draw(st.integers(0, 1000))
    fill = data.draw(st.sampled_from([None, 0, 1]))
    left = "v" if fill is None else f"v.fillna({fill})"
    pairs = [
        (fill if a is None else a, b) for a, b in zip(v.to_pylist(), w.to_pylist(), strict=True)
    ]
    try:
        wanted = [
            None if a is None or b is None else _STEP[second](_STEP[first](a, b), number)
            for a, b in pairs
        ]
    except ZeroDivisionError:
        with pytest.raises(TransformError):
            _derive(f"({left} {first} w) {second} {number}", v=v, w=w)
        return
    held = [x for x in wanted if x is not None]
    low, high = min(held, default=0), max(held, default=0)
    fits = low >= -(2**63) and high < (2**64 if low >= 0 else 2**63)
    expression = f"({left} {first} w) {second} {number}"
    if fits and any(x is not None for x in (*v.to_pylist(), *w.to_pylist())):
        made = _derive(expression, v=v, w=w).to_pylist()
        assert [x if held else None for x in made] == wanted
    elif not fits:
        with pytest.raises(TransformError):
            _derive(expression, v=v, w=w)


def test_a_run_writes_the_exact_numbers() -> None:
    column = pa.array([1, 30_000_000, None], pa.int32())
    op = {"op": "derive", "column": "made", "expression": "v * 100"}
    assert _pipeline(op, v=column).column("made").to_pylist() == [100, 3_000_000_000, None]
