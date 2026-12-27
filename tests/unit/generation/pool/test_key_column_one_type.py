"""A key column holds one key class: a mixed column is refused, not keyed by its first value.

`pa.Array.from_pandas` types an object column from its leading values, so `[aware, naive]` and
`[naive, aware]` would key differently by order. The draw refuses a mixed column with one code on
every install; each one-class column draws the same with and without the native companion.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest

from decoy_engine.generation.pool import GenerationError, _sampler

SEED = bytes(range(32))
NAIVE = datetime(2024, 1, 2, 3, 4, 5)
AWARE = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _draw(values: list[Any], pool_size: int = 1000) -> list[int]:
    series = pd.Series(values, dtype=object)
    return _sampler.derive_pool_indices(
        series, seed=SEED, namespace="ns.col", pool_size=pool_size
    ).tolist()


@pytest.fixture(params=["with_companion", "companion_hidden"])
def install(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "companion_hidden":
        monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: None)
    return str(request.param)


@pytest.mark.parametrize(
    "values",
    [[AWARE, NAIVE], [NAIVE, AWARE], [True, 2], [1, "a"]],
    ids=["aware-naive", "naive-aware", "bool-int", "int-text"],
)
def test_a_mixed_key_column_is_refused(values: list[Any], install: str) -> None:
    with pytest.raises(GenerationError) as caught:
        _draw(values)
    assert caught.value.code == "key_column_mixed_types"
    assert "2024" not in str(caught.value)


@pytest.mark.parametrize(
    "values",
    [
        [NAIVE, datetime(2025, 1, 1)],
        [AWARE, datetime(2025, 1, 1, tzinfo=timezone.utc)],
        ["a", "b"],
        [True, False],
        [date(2024, 1, 1), date(2024, 1, 2)],
        [Decimal("1.5"), Decimal("2.5")],
    ],
    ids=["naive", "aware", "text", "bool", "date", "decimal"],
)
def test_a_one_class_object_column_draws_the_same_on_both_installs(
    values: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    with_companion = _draw(values)
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: None)
    assert _draw(values) == with_companion


# --- an object column of aware timestamps keeps nanoseconds ---------------------------------------

_BASE = pd.Timestamp("2024-01-01", tz="UTC")
_NS_APART = [_BASE, _BASE + pd.Timedelta(1, "ns")]


def test_object_aware_ns_keys_stay_distinct(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two aware timestamps one nanosecond apart in an object Series are two keys: Arrow infers a
    microsecond unit from an object column, so the native path must decline it."""
    from decoy_engine.generation.pool._keyed_draw import native_key_array

    keys = pd.Series(_NS_APART, dtype=object)
    native = native_key_array(keys)
    assert native is None or native[0].as_py() != native[1].as_py()
    typed = pd.Series(_NS_APART, dtype="datetime64[ns, UTC]")
    expected = _sampler.derive_pool_indices(typed, seed=SEED, namespace="ns.col", pool_size=10**6)
    assert _draw(_NS_APART, pool_size=10**6) == expected.tolist()
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: None)
    assert _draw(_NS_APART, pool_size=10**6) == expected.tolist()
    assert expected[0] != expected[1]


def test_a_text_arrow_cannot_hold_is_refused_by_the_reference_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lone surrogate has no Arrow form, so the compiled kernel is not offered the column and
    the reference refuses the cell with the same coded error as a run without the companion."""
    from decoy_engine.generation.pool._keyed_draw import native_key_array
    from decoy_engine.internal.cell_text import UnreadableCellError

    keys = pd.Series(["\ud800"], dtype=object)
    assert native_key_array(keys) is None
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: object())
    with pytest.raises(UnreadableCellError) as refused:
        _sampler.derive_pool_indices(keys, seed=SEED, namespace="ns.col", pool_size=7)
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None
