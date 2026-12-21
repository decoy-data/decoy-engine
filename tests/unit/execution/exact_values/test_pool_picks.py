"""`pool_picks`: picked pool values become one exact column array.

EXACT-PRODUCED-INTS E5. The integer domain comes from the whole pool, so every chunk of one
column gets the same dtype, a pool null and a source null are both kept, and no pick passes
through a float. Values are synthetic.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.internal.exact_values import pool_picks

BIG = 2**53 + 1
U_BIG = 2**63 + 5


def _pool(values: list[Any]) -> np.ndarray[Any, Any]:
    arr = np.empty(len(values), dtype=object)
    arr[:] = values
    arr.setflags(write=False)
    return arr


def _take(idx: list[int]) -> Any:
    positions = np.array(idx, dtype=np.int64)
    return lambda values: values[positions]


def _cells(array: Any) -> list[Any]:
    return [None if pd.isna(v) else int(v) for v in array]


def test_a_signed_pool_without_a_null_is_a_numpy_int64() -> None:
    got = pool_picks(_pool([BIG, BIG + 2]), _take([1, 0, 1]))
    assert isinstance(got, np.ndarray) and got.dtype == np.int64
    assert got.tolist() == [BIG + 2, BIG, BIG + 2]


@pytest.mark.parametrize("narrow", [np.int8, np.int16, np.int32, np.uint8, np.uint16, np.uint32])
def test_a_narrow_numpy_pool_widens_to_int64(narrow: type[np.integer[Any]]) -> None:
    pool = np.array([7, 9], dtype=narrow)
    plain = pool_picks(pool, _take([1, 0]))
    assert isinstance(plain, np.ndarray) and plain.dtype == np.int64
    assert plain.tolist() == [9, 7]
    beside_null = pool_picks(pool, _take([1, 0]), np.array([False, True]))
    assert beside_null.dtype == pd.Int64Dtype() and _cells(beside_null) == [9, None]


def test_a_byte_swapped_uint64_pool_stays_uint64() -> None:
    pool = np.array([U_BIG, 7], dtype=np.dtype(np.uint64).newbyteorder("S"))
    plain = pool_picks(pool, _take([0, 1]))
    assert plain.dtype == np.uint64 and plain.tolist() == [U_BIG, 7]
    beside_null = pool_picks(pool, _take([0, 1]), np.array([False, True]))
    assert beside_null.dtype == pd.UInt64Dtype() and _cells(beside_null) == [U_BIG, None]


def test_the_domain_comes_from_the_whole_pool_not_from_the_picks() -> None:
    pool = _pool([7, U_BIG])
    only_small = pool_picks(pool, _take([0, 0]))
    only_large = pool_picks(pool, _take([1, 1]))
    assert only_small.dtype == np.uint64 and only_large.dtype == np.uint64
    assert only_small.tolist() == [7, 7] and only_large.tolist() == [U_BIG, U_BIG]


def test_a_pool_null_is_kept_and_the_neighbours_stay_exact() -> None:
    got = pool_picks(_pool([BIG, None, BIG + 2]), _take([0, 1, 2, 1]))
    assert str(got.dtype) == "Int64"
    assert _cells(got) == [BIG, None, BIG + 2, None]


def test_an_unsigned_pool_with_a_null_is_uint64_nullable() -> None:
    got = pool_picks(_pool([U_BIG, None, U_BIG + 2]), _take([2, 1, 0]))
    assert str(got.dtype) == "UInt64"
    assert _cells(got) == [U_BIG + 2, None, U_BIG]


def test_a_nullable_pool_stays_nullable_when_no_pick_is_null() -> None:
    # A chunk that happens to avoid the null must still match a chunk that does not.
    got = pool_picks(_pool([BIG, None]), _take([0, 0]))
    assert str(got.dtype) == "Int64"
    assert _cells(got) == [BIG, BIG]


def test_a_source_null_is_kept_over_a_null_free_pool() -> None:
    got = pool_picks(_pool([BIG, BIG + 2]), _take([0, 1, 0]), np.array([False, True, False]))
    assert str(got.dtype) == "Int64"
    assert _cells(got) == [BIG, None, BIG]


def test_a_source_null_and_a_pool_null_are_both_kept() -> None:
    mask = np.array([False, False, True, False])
    got = pool_picks(_pool([U_BIG, None]), _take([0, 1, 0, 0]), mask)
    assert _cells(got) == [U_BIG, None, None, U_BIG]


def test_a_sampler_that_returns_a_series_of_cells_is_read_exactly() -> None:
    def sample(values: np.ndarray[Any, Any]) -> pd.Series:
        return pd.Series([values[0], pd.NA, values[2]])

    got = pool_picks(_pool([BIG, None, BIG + 4]), sample, np.array([False, False, False]))
    assert _cells(got) == [BIG, None, BIG + 4]


def test_the_sampler_is_not_handed_a_float_view_of_an_integer_pool() -> None:
    seen: list[Any] = []

    def sample(values: np.ndarray[Any, Any]) -> Any:
        seen.append(values)
        return values[np.array([0, 1])]

    pool_picks(_pool([BIG, None]), sample)
    assert seen
    assert all(v.dtype != np.float64 for v in seen)
    assert pd.Series(list(seen[0])).dtype == object


def test_a_text_pool_is_object_text_with_none_for_a_source_null() -> None:
    got = pool_picks(_pool(["a", "b", "c"]), _take([0, 1, 2]), np.array([False, True, False]))
    assert got.dtype == object
    assert list(got) == ["a", None, "c"]


def test_a_float_pool_is_float64_with_nan_for_a_null() -> None:
    got = pool_picks(_pool([0.5, 1.5]), _take([0, 1, 0]), np.array([False, True, False]))
    assert got.dtype == np.float64
    assert np.isnan(got[1]) and got[0] == 0.5


@pytest.mark.parametrize("pool", [[BIG, 2.5], [-1, U_BIG]])
def test_a_pool_with_no_single_exact_type_keeps_the_original_cells(pool: list[Any]) -> None:
    got = pool_picks(_pool(pool), _take([0, 1]))
    assert got.dtype == object
    assert list(got) == pool
