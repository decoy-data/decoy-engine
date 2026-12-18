"""The compiled index kernel's keyed categorical picks equal the Python loop's, byte for byte.

Only an int64 column or a column of plain strings goes through the kernel; every other source
(float, bool, categorical, mixed) stays on the Python loop, so no lane gains a source type."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine._run_threads import kernel_witness
from decoy_engine.execution._strategies._categorical import (
    _build_cdf,
    keyed_categorical_picks,
    native_keyed_picks,
)
from decoy_engine.generation.pool._sampler import compiled_index_kernel

KEY = b"k" * 32
CATEGORIES = ["red", "green", "blue", "amber", "violet"]
STRINGS = ["a", "b", None, "a", "ñ", "", "long value " * 40, "b", None, "c"] * 30
INTS = [1, 2, 3, 1, -7, 2**40, 0, 3, 2, 9] * 30


def _series(kind: str) -> pd.Series:
    if kind == "string":
        return pd.Series(STRINGS, dtype=object)
    return pd.Series(INTS, dtype="int64")


def _both(source: pd.Series, cdf: list[int] | None) -> tuple[Any, Any]:
    na = source.isna().to_numpy()
    kwargs: dict[str, Any] = {
        "key": KEY,
        "namespace": "ns_cat",
        "categories": CATEGORIES,
        "cdf": cdf,
    }
    return native_keyed_picks(source, na, **kwargs), keyed_categorical_picks(source, na, **kwargs)


@pytest.mark.parametrize("kind", ["string", "int64"])
@pytest.mark.parametrize("weighted", [False, True], ids=["uniform", "weighted"])
def test_the_kernel_route_equals_the_python_loop(kind: str, weighted: bool) -> None:
    cdf = _build_cdf([5, 1, 1, 3, 2]) if weighted else None
    native, python = _both(_series(kind), cdf)
    assert native is not None
    assert native == python
    assert len(set(native) - {None}) > 1, "the draw must spread over several categories"


@pytest.mark.skipif(compiled_index_kernel() is None, reason="needs the native companion")
@pytest.mark.parametrize("kind", ["string", "int64"])
def test_the_kernel_route_notes_the_compiled_kernel(kind: str) -> None:
    source = _series(kind)
    with kernel_witness() as witness:
        native_keyed_picks(
            source,
            source.isna().to_numpy(),
            key=KEY,
            namespace="ns_cat",
            categories=CATEGORIES,
            cdf=None,
        )
    assert witness.compiled is True


@pytest.mark.parametrize(
    "source",
    [
        pd.Series([1.0, 2.0, 1.0], dtype="float64"),
        pd.Series([True, False, True], dtype="bool"),
        pd.Series(["a", "b", "a"], dtype="category"),
        pd.Series(["a", 1, "a"], dtype=object),
        pd.Series([None, None], dtype=object),
        pd.Series([1, None, 3], dtype="Int64"),
    ],
    ids=["float", "bool", "categorical", "mixed", "all-null", "nullable-int"],
)
def test_every_other_source_stays_on_the_python_loop(source: pd.Series) -> None:
    na = source.isna().to_numpy()
    assert (
        native_keyed_picks(source, na, key=KEY, namespace="ns_cat", categories=CATEGORIES, cdf=None)
        is None
    )
    assert np.asarray(na).dtype == bool
