"""MASK-VALUE-KEYED S2: the keyed cardinality modes over a faker pool (plan 4.1 and 7.1)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from decoy_engine.determinism._derive import derive_index
from decoy_engine.generation.pool import CardinalityMode, PoolSampler, faker_key_bytes
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._modes._value_keyed_modes import (
    distinct_sources,
    keyed_slots,
    scale_target,
)

KEY = bytes(range(32))
NS = "t.c|faker|name"
M = CardinalityMode


class _Pool:
    def __init__(self, values: list[str]) -> None:
        self.values = np.array(values, dtype=object)
        self.size = len(values)


def _homes(source: pd.Series, size: int) -> np.ndarray:
    return np.array(
        [
            derive_index(KEY, NS, faker_key_bytes(v), pool_size=size)
            for v in source.dropna().unique()
        ]
    )


def _sample(values: list[str], source: list, mode: M, scale: float = 2.0) -> pd.Series:
    pool = _Pool(values)
    return PoolSampler().sample(
        pool,  # type: ignore[arg-type]
        len(source),
        mode=mode,
        seed=KEY,
        source=pd.Series(source),
        namespace=NS,
        deterministic=True,
        scale=scale,
        table="t",
        column="c",
    )


def test_distinct_sources_merges_equal_keys_and_keeps_nulls_positional():
    composed, decomposed = "é", "é"  # one NFC key
    d = distinct_sources(pd.Series([composed, None, decomposed, "x", "x"]))
    assert len(d.key_bytes) == 2
    assert d.positions.tolist() == [0, 2, 3, 4]
    assert d.value_of_row.tolist() == [0, 0, 1, 1]
    out = d.gather(np.array(["A", "B"], dtype=object))
    assert out.tolist()[0] == "A" and out[1] is pd.NA and out.tolist()[2:] == ["A", "B", "B"]


def test_distinct_sources_of_an_empty_or_all_null_column_is_empty():
    for column in ([], [None, None]):
        d = distinct_sources(pd.Series(column, dtype=object))
        assert d.key_bytes == [] and len(d.positions) == 0


@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY])
def test_unique_and_match_give_each_distinct_source_its_own_value(mode):
    pool = [f"n{i}" for i in range(40)]
    src = [f"s{i}" for i in range(25)]
    out = _sample(pool, [*src, *src[:5], None], mode)
    pairs = {(s, o) for s, o in zip([*src, *src[:5], None], out, strict=True) if s is not None}
    assert len({o for _, o in pairs}) == len({s for s, _ in pairs}) == 25 == len(pairs)
    assert out.iloc[-1] is pd.NA


def test_a_value_with_a_free_home_slot_keeps_its_reuse_output():
    pool = [f"n{i}" for i in range(500)]
    out = _sample(pool, ["only"], M.UNIQUE)
    assert out.iloc[0] == pool[derive_index(KEY, NS, faker_key_bytes("only"), pool_size=500)]


def test_unique_refuses_when_the_pool_holds_fewer_distinct_values_than_the_column():
    with pytest.raises(GenerationError) as info:
        _sample(["a", "a", "b", "b"], ["x", "y", "z"], M.UNIQUE)
    assert info.value.code == "uniqueness_impossible"
    assert "t.c" in str(info.value) and "3" in str(info.value) and "2" in str(info.value)
    assert "'x'" not in str(info.value)


def test_a_pool_that_repeats_values_still_delivers_one_pool_value_per_source():
    out = _sample(["a", "a", "b", "b"], ["x", "y"], M.MATCH_SOURCE_CARDINALITY)
    assert sorted(out) == ["a", "b"]


def test_empty_source_and_all_null_source_deliver_nulls_and_empty_pool_refuses():
    assert _sample(["a"], [], M.UNIQUE).empty
    assert _sample(["a"], [None, None], M.UNIQUE).isna().all()
    with pytest.raises(GenerationError) as info:
        _sample([], ["x"], M.UNIQUE)
    assert info.value.code == "uniqueness_impossible"


def test_scale_at_or_above_one_uses_the_home_slot_and_refuses_a_shared_value():
    pool = [f"n{i}" for i in range(500)]
    out = _sample(pool, ["a", "b", "a"], M.SCALE_SOURCE_CARDINALITY, scale=2)
    for src, got in zip(["a", "b", "a"], out, strict=True):
        assert got == pool[derive_index(KEY, NS, faker_key_bytes(src), pool_size=500)]
    with pytest.raises(GenerationError) as info:
        _sample(["a", "a"], ["x", "y"], M.SCALE_SOURCE_CARDINALITY, scale=2)
    assert info.value.code == "uniqueness_impossible"


def test_scale_below_one_allows_at_most_the_target_of_drawn_pool_values():
    assert scale_target(8, 0.5) == 4 and scale_target(1, 0.1) == 1
    out = _sample(
        ["A", "A", "B", "B"], [f"s{i}" for i in range(8)], M.SCALE_SOURCE_CARDINALITY, 0.5
    )
    assert set(out) <= {"A", "B"}
    with pytest.raises(GenerationError):
        _sample(
            [f"n{i}" for i in range(500)],
            [f"s{i}" for i in range(10)],
            M.SCALE_SOURCE_CARDINALITY,
            0.2,
        )


def test_the_error_and_its_frames_hold_no_key_material():
    marker = b"MARKERMARKERMARKERMARKERMARKER12"
    d = distinct_sources(pd.Series(["x", "y", "z"]))
    with pytest.raises(GenerationError) as info:
        keyed_slots(
            M.UNIQUE,
            mask_key=marker,
            namespace=NS,
            distinct=d,
            home_slots=np.array([0, 1, 0]),
            pool_values=np.array(["a", "a"], dtype=object),
            scale=1.0,
        )
    assert marker.decode() not in str(info.value)
