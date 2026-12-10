"""Floors the stored marginals prove, lossy integers, and constructor integrity."""

from __future__ import annotations

import copy
from typing import Any

import pytest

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
