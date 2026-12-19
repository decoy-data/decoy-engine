"""TYPE-ROUNDTRIP S2: `derived` reads a redacted nullable column as Python scalars (AT-30).

A nullable integer or boolean frame column hands `itertuples` NumPy scalars, and the expression
evaluator is written for Python ones.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import numpy as np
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


# A job with no redaction must keep its exact ids and its column type


def run_handler(frame: pd.DataFrame, bounds: dict[str, float] | None = None) -> pd.DataFrame:
    cfg: tuple[tuple[str, Any], ...] = (("expression", "c"),)
    if bounds is not None:
        cfg += (("bounds", bounds),)
    seed = dataclasses.replace(ws.derived("c"), provider_config=cfg)
    ctx = SimpleNamespace(current_table="t")
    out, _ = _derived.DerivedStrategyHandler().run(frame, "d", seed, ctx)  # type: ignore[arg-type]
    return out


def test_at30_bounds_keep_an_exact_integer_above_2_pow_53() -> None:
    big = 2**53 + 1
    frame = pd.DataFrame({"c": pd.array([big, -5], dtype="Int64")})
    out = run_handler(frame, {"min": 0})
    assert [repr(v) for v in out["d"].tolist()[:2]] == [repr(big), "0"]
    assert out["d"].tolist()[0] == big


def test_at30_bounds_inside_the_range_leave_the_integer_unchanged() -> None:
    big = 2**53 + 1
    frame = pd.DataFrame({"c": pd.array([big], dtype="Int64")})
    assert run_handler(frame, {"min": 0, "max": 2.0**60})["d"].tolist() == [big]


@pytest.mark.parametrize(("dtype", "want"), [("UInt32", "uint32"), ("Int32", "int32")])
def test_at30_another_nullable_integer_dtype_keeps_its_type_through_an_identity(
    dtype: str, want: str
) -> None:
    frame = pd.DataFrame({"c": pd.array([7, 8], dtype=dtype)})
    out = run_handler(frame)
    assert str(out["d"].dtype) == want
    assert out["d"].tolist() == [7, 8]


# NumPy scalars never reach the evaluator, the bounds or the functions: one conversion, in the row reader


def _cells(frame: pd.DataFrame, column: str) -> list[Any]:
    return [None if pd.isna(v) else int(v) for v in frame[column].astype(object)]


def _run_expression(
    frame: pd.DataFrame, expression: str, bounds: dict[str, float] | None = None
) -> pd.DataFrame:
    cfg: tuple[tuple[str, Any], ...] = (("expression", expression),)
    if bounds is not None:
        cfg += (("bounds", bounds),)
    seed = dataclasses.replace(ws.derived(expression), provider_config=cfg)
    out, _ = _derived.DerivedStrategyHandler().run(
        frame,
        "d",
        seed,
        SimpleNamespace(current_table="t"),  # type: ignore[arg-type]
    )
    return out


def test_a_bound_that_is_exact_as_a_float_clips_the_adjacent_unsigned_value() -> None:
    frame = pd.DataFrame({"c": pd.array([2**63 + 5, None, 2**63 + 5], dtype="UInt64")})
    out = _run_expression(frame, "c", {"max": 2.0**63})
    assert _cells(out, "d") == [2**63, None, 2**63]


def test_unsigned_subtraction_goes_below_zero_instead_of_wrapping() -> None:
    frame = pd.DataFrame({"c": pd.array([2**63 + 5, None, 2**63 + 5], dtype="UInt64")})
    out = _run_expression(frame, "c - 9223372036854775814")
    assert _cells(out, "d") == [-1, None, -1]


def test_slice_takes_a_nullable_unsigned_index() -> None:
    frame = pd.DataFrame({"c": pd.array([1, None, 2], dtype="UInt64")})
    out = _run_expression(frame, 'slice("abc", c)')
    assert out["d"].tolist() == ["bc", None, "c"]


def test_no_numpy_scalar_leaves_the_row_reader() -> None:
    frame = pd.DataFrame(
        {
            "u": pd.array([1, None], dtype="UInt64"),
            "i": pd.array([1, None], dtype="Int32"),
            "n": pd.Series([1, 2], dtype="int16"),
        }
    )
    for row in _derived._row_cells(frame, ["u", "i", "n"]):
        assert not any(isinstance(v, np.generic) for v in row)


def test_an_integer_bound_above_2_pow_53_is_not_rounded_down() -> None:
    big = 2**63 + 1
    frame = pd.DataFrame({"c": pd.array([big], dtype="UInt64")})
    assert _cells(_run_expression(frame, "c", {"max": big}), "d") == [big]


def test_an_integer_bound_above_2_pow_53_is_not_rounded_up() -> None:
    frame = pd.DataFrame({"c": pd.array([2**53 + 4], dtype="Int64")})
    assert _cells(_run_expression(frame, "c", {"max": 2**53 + 3}), "d") == [2**53 + 3]


def test_a_float_clipped_by_an_integer_bound_stays_a_float() -> None:
    frame = pd.DataFrame({"c": [5.5]})
    out = _run_expression(frame, "c", {"max": 3})
    assert out["d"].tolist() == [3.0]
    assert type(out["d"].tolist()[0]) is float


@pytest.mark.parametrize(
    ("dtype", "want"),
    [("UInt32", "uint32"), ("Int8", "int8"), ("UInt64", "uint64"), ("Int64", "int64")],
)
def test_an_all_missing_bare_reference_keeps_the_source_integer_width(
    dtype: str, want: str
) -> None:
    frame = pd.DataFrame({"c": pd.array([None, None], dtype=dtype)})
    out = _run_expression(frame, "c")
    assert pa.Array.from_pandas(out["d"]).type == pa.from_numpy_dtype(np.dtype(want))
    assert out["d"].isna().tolist() == [True, True]


def test_a_float32_cell_keeps_its_text_rendering_in_concat() -> None:
    frame = pd.DataFrame({"c": pd.array([0.1], dtype="Float32")})
    assert _run_expression(frame, 'concat(c, "")')["d"].iloc[0] == "0.1"


def test_a_numpy_float_cell_is_left_alone_by_the_row_reader() -> None:
    frame = pd.DataFrame({"f": pd.array([0.1], dtype="Float32")})
    (row,) = _derived._row_cells(frame, ["f"])
    assert isinstance(row[0], np.float32)
