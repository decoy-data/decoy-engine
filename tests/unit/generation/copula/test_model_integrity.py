"""Floors the stored marginals prove, lossy integers, and constructor integrity."""

from __future__ import annotations

import copy
import json
from collections import UserString
from enum import Enum, IntEnum
from fractions import Fraction
from typing import Any

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.copula import ColumnMarginal, GaussianCopulaModel, Suppression


def _numeric(edges: tuple[Any, ...] = tuple(range(11)), counts: Any = (10,) * 10) -> ColumnMarginal:
    return ColumnMarginal("x", "numeric", "float64", 0, 100, bin_edges=edges, bin_counts=counts)


def _split(first: int, second: int) -> ColumnMarginal:
    return ColumnMarginal(
        "c", "categorical", "object", 0, 100, top_values=(("a", first), ("b", second))
    )


def _model(
    cat: ColumnMarginal,
    correlation: tuple[float, ...] = (0.5,),
    suppressed: tuple[Suppression, ...] = (),
) -> GaussianCopulaModel:
    return GaussianCopulaModel(100, (_numeric(), cat), correlation, suppressed)


def test_a_balanced_model_loads() -> None:
    assert _model(_split(50, 50)).correlation == (0.5,)


def test_an_omitted_suppression_for_a_rare_category_is_refused() -> None:
    with pytest.raises(ValueError, match="marginals require suppressed"):
        _model(_split(99, 1))


def test_a_rare_category_needs_its_row_zeroed_and_listed() -> None:
    with pytest.raises(ValueError, match="omits a variable"):
        _model(_split(99, 1), (0.0,))
    listed = (Suppression(1, "distinguished_rows"),)
    assert _model(_split(99, 1), (0.0,), listed).suppressed == listed


def test_too_many_bins_for_the_rows_must_be_suppressed() -> None:
    fine = _numeric(tuple(range(21)), (5,) * 20)
    with pytest.raises(ValueError, match="marginals require suppressed"):
        GaussianCopulaModel(100, (fine, _split(50, 50)), (0.5,))


def test_lossy_integer_edges_are_refused_before_the_order_check() -> None:
    data = _model(_split(50, 50)).to_dict()
    data["columns"][0]["bin_edges"] = [9007199254740993, 9007199254740992, *range(2, 11)]
    with pytest.raises(ValueError, match="out_of_range"):
        GaussianCopulaModel.from_dict(data)


def test_exact_large_integer_edges_load() -> None:
    data = _model(_split(50, 50)).to_dict()
    data["columns"][0]["bin_edges"] = [2**53 + 2 * i for i in range(11)]
    assert len(GaussianCopulaModel.from_dict(data).columns[0].bin_edges) == 11


def test_a_mapping_that_is_not_a_dict_is_refused() -> None:
    data = _model(_split(50, 50)).to_dict()

    class Loose(dict):  # type: ignore[type-arg]
        pass

    with pytest.raises(TypeError):
        GaussianCopulaModel.from_dict(Loose(data))


def test_editing_the_callers_lists_after_validation_changes_nothing() -> None:
    edges = list(range(11))
    counts = [10] * 10
    top = [("a", 50), ("b", 50)]
    model = GaussianCopulaModel(
        100,
        (
            ColumnMarginal("x", "numeric", "float64", 0, 100, bin_edges=edges, bin_counts=counts),  # type: ignore[arg-type]
            ColumnMarginal("c", "categorical", "object", 0, 100, top_values=top),  # type: ignore[arg-type]
        ),
        (0.5,),
    )
    before = copy.deepcopy(model.to_dict())
    edges[0] = float("nan")
    counts[0] = -1
    top[0] = ("zz", 1)
    assert model.to_dict() == before


@pytest.mark.parametrize(
    "extra", [{"bin_counts": (1,)}, {"other_count": 3}, {"bin_edges": (0.0, 1.0)}]
)
def test_an_empty_column_with_inactive_fields_is_refused(extra: dict[str, Any]) -> None:
    empty = ColumnMarginal("e", "empty", "object", 100, 0, **extra)
    with pytest.raises(ValueError, match="empty column"):
        GaussianCopulaModel(100, (_numeric(), _split(50, 50), empty), (0.5,))


def _sparse_pair(correlation: tuple[float, ...], suppressed: tuple[Suppression, ...] = ()) -> Any:
    sparse = ColumnMarginal("a", "numeric", "float64", 60, 40, bin_edges=(0, 1), bin_counts=(40,))
    dense = ColumnMarginal("b", "numeric", "float64", 0, 100, bin_edges=(0, 1), bin_counts=(100,))
    return GaussianCopulaModel(100, (sparse, dense), correlation, suppressed)


def test_nulls_count_as_their_own_state_for_the_floor() -> None:
    half_null = ColumnMarginal(
        "c", "categorical", "object", 50, 50, top_values=(("a", 50),), other_count=0
    )
    assert _model(half_null).correlation == (0.5,)


def test_a_collapsed_tail_counts_as_one_state_for_the_floor() -> None:
    tail = ColumnMarginal(
        "c", "categorical", "object", 0, 100, top_values=(("a", 2),), other_count=98
    )
    with pytest.raises(ValueError, match="marginals require suppressed"):
        _model(tail)


def test_a_pair_that_cannot_share_the_floor_rows_is_refused() -> None:
    with pytest.raises(ValueError, match="too few shared rows"):
        _sparse_pair((0.0, 0.5, 0.0))


def test_suppressing_the_sparse_variable_makes_the_pair_valid() -> None:
    listed = (Suppression(0, "pair_rows"),)
    assert _sparse_pair((0.0, 0.0, 0.0), listed).suppressed == listed


def test_the_constructor_refuses_integer_edges_the_reader_refuses() -> None:
    with pytest.raises(ValueError, match="exactly"):
        GaussianCopulaModel(100, (_numeric((2**53, 2**53 + 1), (100,)), _split(50, 50)), (0.5,))


def test_a_count_above_the_wire_limit_is_refused() -> None:
    big = 2**63
    column = ColumnMarginal("x", "numeric", "float64", 0, big, (0, 1), (big,))
    with pytest.raises(ValueError, match="largest supported count"):
        GaussianCopulaModel(big, (column,), ())


@pytest.mark.parametrize("field", [False, True])
def test_a_bool_in_an_inactive_count_is_refused(field: bool) -> None:
    column = ColumnMarginal("x", "numeric", "float64", 0, 100, (0, 1), (100,), (), field)
    with pytest.raises(TypeError):
        GaussianCopulaModel(100, (column,), ())


class _Big(IntEnum):
    ODD = 2**53 + 1
    SMALL = 7


class _Label(str, Enum):
    A = "a"


_EDGE = st.one_of(
    st.integers(-(2**64), 2**64),
    st.floats(allow_nan=True, allow_infinity=True, width=64),
    st.floats(allow_nan=False, allow_infinity=False, width=32).map(np.float32),
    st.floats(allow_nan=True, allow_infinity=True, width=64).map(np.float64),
    st.integers(-(2**63), 2**63 - 1).map(np.int64),
    st.sampled_from([2**53, 2**53 + 1, -(2**53) - 1, _Big.ODD, _Big.SMALL, np.int64(2**53 + 1)]),
)


@settings(max_examples=300, deadline=None)
@given(
    edges=st.lists(_EDGE, min_size=2, max_size=3),
    rows=st.sampled_from([100, 2**63 - 1, 2**63, 2**64, np.int64(100), _Big.SMALL]),
    other=st.sampled_from([0, False, 1, np.int64(0), np.False_]),
)
def test_whatever_the_constructor_accepts_reloads(edges: list[Any], rows: Any, other: Any) -> None:
    n = int(rows) if not isinstance(rows, bool) else 0
    column = ColumnMarginal(
        "x",
        "numeric",
        "float64",
        0,
        rows,
        bin_edges=tuple(edges),
        bin_counts=(rows,) * (len(edges) - 1) if len(edges) == 2 else (n - 1, 1),
        other_count=other,
    )
    try:
        model = GaussianCopulaModel(rows, (column,), ())
    except (ValueError, TypeError):
        return
    assert GaussianCopulaModel.from_dict(model.to_dict()) == model
    assert GaussianCopulaModel.from_dict(json.loads(json.dumps(model.to_dict()))) == model


def test_numpy_and_enum_inputs_are_stored_as_builtins() -> None:
    column = ColumnMarginal(
        _Label.A,  # type: ignore[arg-type]
        "numeric",
        "float64",
        np.int64(0),  # type: ignore[arg-type]
        _Big.SMALL,
        bin_edges=(np.float64(0.5), _Big.SMALL),  # type: ignore[arg-type]
        bin_counts=(np.int64(7),),  # type: ignore[arg-type]
    )
    assert type(column.name) is str and type(column.null_count) is int
    assert [type(e) for e in column.bin_edges] == [float, int]
    assert type(column.bin_counts[0]) is int


def test_a_value_that_changes_in_conversion_is_refused() -> None:
    column = ColumnMarginal(
        "x", "numeric", "float64", 0, 100, bin_edges=(Fraction(1, 3), 2), bin_counts=(100,)
    )
    with pytest.raises(TypeError):
        GaussianCopulaModel(100, (column,), ())


def _numeric_with(**fields: Any) -> ColumnMarginal:
    base: dict[str, Any] = {
        "name": "x",
        "kind": "numeric",
        "dtype": "float64",
        "null_count": 0,
        "non_null_count": 100,
        "bin_edges": (0, 1),
        "bin_counts": (100,),
    }
    return ColumnMarginal(**{**base, **fields})


def test_the_allowlist_types_are_stored_as_builtins() -> None:
    column = _numeric_with(
        name=_Label.A,
        null_count=np.int32(0),
        non_null_count=_Big.SMALL,
        bin_edges=(np.float32(0.5), np.int64(3), _Big.SMALL, 2.5),
        bin_counts=(np.uint8(7),),
    )
    assert type(column.name) is str and type(column.null_count) is int
    assert type(column.non_null_count) is int
    assert [type(e) for e in column.bin_edges] == [float, int, int, float]
    assert type(column.bin_counts[0]) is int
    assert type(GaussianCopulaModel(100, (_numeric(), _split(50, 50)), (0.5,)).row_count) is int


@pytest.mark.parametrize(
    "build",
    [
        lambda: GaussianCopulaModel(
            100,
            (_numeric_with(null_count=np.ma.masked_array(0)),),  # type: ignore[arg-type]
            (),
        ),
        lambda: GaussianCopulaModel(
            100,
            (_numeric_with(kind=UserString("numeric")),),
            (),
        ),
        lambda: GaussianCopulaModel(
            100,
            (_numeric(), _split(99, 1)),
            (0.0,),
            (Suppression(1, UserString("distinguished_rows")),),  # type: ignore[arg-type]
        ),
        lambda: GaussianCopulaModel(100, (_numeric_with(null_count=np.array(0)),), ()),
        lambda: GaussianCopulaModel(100, (_numeric_with(bin_edges=(Fraction(1, 2), 1)),), ()),
        lambda: GaussianCopulaModel(Fraction(100), (_numeric(),), ()),  # type: ignore[arg-type]
        lambda: GaussianCopulaModel(np.timedelta64(100, "ns"), (_numeric(),), ()),  # type: ignore[arg-type]
        lambda: GaussianCopulaModel(
            100, (_numeric_with(bin_edges=(np.timedelta64(0, "s"), 1)),), ()
        ),
        lambda: GaussianCopulaModel(100, (_numeric_with(name=UserString("x")),), ()),
    ],
)
def test_a_type_off_the_allowlist_is_refused_at_construction(build: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        build()
