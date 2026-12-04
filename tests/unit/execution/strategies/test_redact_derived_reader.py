"""TYPE-ROUNDTRIP S2: `derived` reads a redacted nullable column as Python scalars (AT-30).

A nullable integer or boolean frame column hands `itertuples` NumPy scalars, and the expression
evaluator is written for Python ones.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._strategies import _derived
from tests.parity._d1a_hash_data import column_seed
from tests.unit.execution.strategies import _shuffle_exact_support as sup
from tests.unit.execution.when import _write_support as ws

ROUTES = ["full", "sequential"]


def rseed(literal: Any) -> Any:
    seed = column_seed("redact", namespace=None, provider_config=(("redact_with", literal),))
    return seed


def derived(expression: str, bounds: float | None = None) -> Any:
    seed = ws.derived(expression)
    if bounds is None:
        return seed
    cfg = (*seed.provider_config, ("bounds", {"max": bounds}))
    return dataclasses.replace(seed, provider_config=cfg)


def run_derived(c: pa.Array, literal: Any, d: Any, route: str) -> list[Any]:
    table = pa.table({"c": c})
    shape = sup.job({"T": table}, {}, extra={"T": {"c": rseed(literal), "d": d}})
    return sup.run(shape, route).outputs["T"].column("d").to_pylist()


@pytest.mark.parametrize("route", ROUTES)
def test_at30_bounds_clip_a_redacted_integer(route: str) -> None:
    c = pa.array([5, None, 7], pa.int64())
    assert run_derived(c, 7, derived("c", bounds=3), route) == [3, None, 3]


@pytest.mark.parametrize("route", ROUTES)
def test_at30_slice_takes_a_redacted_integer_as_an_index(route: str) -> None:
    c = pa.array([5, None, 7], pa.int64())
    assert run_derived(c, 1, derived('slice("abc", c)'), route) == ["bc", None, "bc"]


@pytest.mark.parametrize("route", ROUTES)
def test_at30_adding_a_redacted_bool_gives_an_integer(route: str) -> None:
    c = pa.array([False, None, True], pa.bool_())
    assert run_derived(c, True, derived("c + c"), route) == [2, None, 2]


def test_at30_row_cells_gives_python_scalars_and_leaves_missing_cells_alone() -> None:
    frame = pd.DataFrame(
        {
            "i": pd.array([5, None], dtype="Int64"),
            "b": pd.array([True, None], dtype="boolean"),
            "f": [1.5, float("nan")],
        }
    )
    rows = list(_derived._row_cells(frame, ["i", "b", "f"]))
    first, second = rows
    assert type(first[0]) is int
    assert type(first[1]) is bool
    assert type(first[2]) is float
    assert second[0] is pd.NA
    assert second[1] is pd.NA
