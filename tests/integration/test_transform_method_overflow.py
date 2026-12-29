"""A method call over whole numbers gives the true result or is refused, never a wrapped one."""

from __future__ import annotations

import random
from collections.abc import Callable
from itertools import accumulate
from math import prod
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._transforms import TransformError
from tests.integration.test_transform_whole_numbers import _derive, _kept

HIGH = 2**63 - 1


def _refused(expression: str, **columns: Any) -> None:
    with pytest.raises(TransformError) as raised:
        _derive(expression, **columns)
    assert raised.value.code == reasons.runtime.DERIVE_EXPRESSION_ERROR


@pytest.mark.parametrize("blank", [[], [None]], ids=["full", "empty_cell"])
@pytest.mark.parametrize(
    "expression",
    [
        "v.sum()",
        "v.cumsum()",
        "v.prod()",
        "v.cumprod()",
        "v.add(v)",
        "v.mul(3)",
        "v.pow(2)",
        "v.agg('sum')",
        "v.values.sum()",
        "v.sum() + 1",
        "v.fillna(v.sum())",
        "v.cumsum().max()",
    ],
)
def test_a_result_past_64_bits_is_refused(expression: str, blank: list[None]) -> None:
    _refused(expression, v=pa.array([HIGH, 2, *blank], pa.int64()))


def test_the_absolute_value_of_the_lowest_number_is_refused() -> None:
    _refused("v.abs()", v=pa.array([-(2**63), 5], pa.int64()))
    assert _derive("v.abs()", v=pa.array([-HIGH, 5], pa.int64())).to_pylist() == [HIGH, 5]


def test_a_filter_with_a_wrapped_total_is_refused() -> None:
    with pytest.raises(TransformError) as raised:
        _kept("v > v.sum()", v=pa.array([HIGH, 2], pa.int64()))
    assert raised.value.code == reasons.runtime.FILTER_EXPRESSION_ERROR


def test_a_calculation_with_the_row_number_is_exact() -> None:
    v = pa.array([1, 1, 1], pa.int64())
    assert _derive(f"index * {HIGH}", v=v).to_pylist() == [0, HIGH, 2 * HIGH]
    _refused(f"index * {2 * HIGH}", v=v)


@pytest.mark.parametrize(
    ("expression", "result"),
    [
        ("v.max()", [HIGH, HIGH, HIGH]),
        ("v.fillna(9)", [HIGH, 2, 9]),
        ("v.count()", [2, 2, 2]),
        ("v.clip(0, 3)", [3, 2, None]),
        ("v.shift(1)", [None, HIGH, 2]),
        ("v.floordiv(2)", [HIGH // 2, 1, None]),
    ],
)
def test_a_call_that_stays_inside_is_unchanged(expression: str, result: list[Any]) -> None:
    assert _derive(expression, v=pa.array([HIGH, 2, None], pa.int64())).to_pylist() == result


TOTALS: dict[str, Callable[[list[int]], list[int]]] = {
    "v.sum()": lambda cells: [sum(cells)] * len(cells),
    "v.cumsum()": lambda cells: list(accumulate(cells)),
    "v.prod()": lambda cells: [prod(cells)] * len(cells),
    "v.abs()": lambda cells: [abs(cell) for cell in cells],
    "v.mul(3)": lambda cells: [cell * 3 for cell in cells],
}


@pytest.mark.parametrize("expression", list(TOTALS))
def test_random_columns_near_the_limit_agree_with_python(expression: str) -> None:
    pick = random.Random(143)
    edges = [HIGH, -HIGH, -(2**63), 2**62, -(2**62), HIGH // 3, 2**32, 3, 1, -1, 0]
    refused = 0
    for _ in range(120):
        cells = [pick.choice(edges) + pick.choice([0, 0, 1]) for _ in range(pick.randint(1, 4))]
        cells = [min(cell, HIGH) for cell in cells]
        wanted = TOTALS[expression](cells)
        try:
            found = _derive(expression, v=pa.array(cells, pa.int64())).to_pylist()
        except TransformError:
            assert not all(-(2**63) <= number <= HIGH for number in wanted), cells
            refused += 1
        else:
            assert found == wanted, cells
    assert 0 < refused < 120
