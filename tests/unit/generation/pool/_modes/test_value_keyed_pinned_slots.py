"""MASK-VALUE-KEYED S2: AT-9 to AT-11 and AT-19 b, d, e, g, h with home slots pinned by the test.

The home draw is replaced by a table of slots, so each case controls which sources collide. The
expected slots come from a plain-Python walk in this file, using only the tag order of the
placement module as an input.
"""

from __future__ import annotations

from unittest import mock

import numpy as np
import pandas as pd
import pytest

from decoy_engine.generation.pool import CardinalityMode as M
from decoy_engine.generation.pool import PoolSampler, ValuePool, faker_key_bytes
from decoy_engine.generation.pool import _sampler as sampler_module
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._modes._one_to_one import _insertion_order

KEY = bytes(range(32))
NS = "t.c|faker|name"


def _pool(values: list[str]) -> ValuePool:
    return ValuePool(
        values=np.array(values, dtype=object),
        provider="p",
        locale="en_US",
        config_hash="pinned",
        seed=b"\x00" * 8,
        size=len(values),
        build_time_ms=0.0,
        backend_type="stub",
        backend_version="0",
        distinct_count=len(set(values)),
    )


def _run(
    pool: list[str],
    source: list,
    pins: dict,
    mode: M,
    scale: float = 2.0,
) -> pd.Series:
    """The public sampler over a real pool, with its index lookup replaced by the pin table.

    The lookup is the module name the sampler hands to the placement code, so the case does not
    depend on how that code takes the draw."""

    def homes(values: pd.Series, **_: object) -> np.ndarray:
        return np.array([pins[v] for v in values.tolist()], dtype=np.int64)

    with mock.patch.object(sampler_module, "derive_pool_indices", homes):
        return PoolSampler().sample(
            _pool(pool),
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


def _oracle(pool: list[str], order_keys: list, pins: dict) -> dict:
    """Open addressing in keyed tag order, claiming pool values (not slots)."""
    key_bytes = [faker_key_bytes(v) for v in order_keys]
    taken: set[str] = set()
    out: dict = {}
    for i in _insertion_order(KEY, NS, key_bytes):
        value = order_keys[i]
        slot = pins[value]
        while pool[slot % len(pool)] in taken:
            slot += 1
        out[value] = pool[slot % len(pool)]
        taken.add(out[value])
    return out


POOL = [f"p{i}" for i in range(8)]
UNIQ = (M.UNIQUE, M.MATCH_SOURCE_CARDINALITY)


@pytest.mark.parametrize("mode", UNIQ)
def test_at19b_a_free_home_slot_is_kept_and_the_shared_slot_goes_by_tag_order(mode):
    pins = {"A": 3, "B": 3, "C": 6}
    got = _run(POOL, ["A", "B", "C", "A"], pins, mode)
    want = _oracle(POOL, ["A", "B", "C"], pins)
    assert got.tolist() == [want["A"], want["B"], want["C"], want["A"]]
    assert want["C"] == "p6"
    assert {want["A"], want["B"]} == {"p3", "p4"}


@pytest.mark.parametrize("mode", UNIQ)
def test_at19d_k_equals_n_uses_every_pool_value_once(mode):
    keys = [f"k{i}" for i in range(8)]
    got = _run(POOL, keys, {k: 0 for k in keys}, mode)
    assert sorted(got.tolist()) == sorted(POOL)


@pytest.mark.parametrize("mode", UNIQ)
def test_at19e_k_above_n_refuses_before_output_with_both_counts(mode):
    keys = [f"k{i}" for i in range(9)]
    with pytest.raises(GenerationError) as info:
        _run(POOL, keys, {k: 0 for k in keys}, mode)
    assert info.value.code == "uniqueness_impossible"
    text = str(info.value)
    assert "9" in text and "8" in text
    assert not any(k in text for k in keys) and "p0" not in text


@pytest.mark.parametrize("mode", UNIQ)
def test_at19g_removing_a_source_frees_its_slot_and_leaves_other_homes_alone(mode):
    pins = {"A": 3, "B": 3, "C": 6}
    both = _run(POOL, ["A", "B", "C"], pins, mode).tolist()
    alone = _run(POOL, ["A", "C"], pins, mode).tolist()
    assert alone[0] == "p3"
    assert alone[1] == both[2] == "p6"


@pytest.mark.parametrize("mode", UNIQ)
def test_at19h_a_pool_that_repeats_values_claims_pool_values_not_slots(mode):
    pool = ["x", "x", "y", "y", "z"]
    pins = {"A": 0, "B": 1, "C": 4}
    got = _run(pool, ["A", "B", "C"], pins, mode).tolist()
    assert sorted(got) == ["x", "y", "z"]
    with pytest.raises(GenerationError):
        _run(pool, ["A", "B", "C", "D"], {**pins, "D": 2}, mode)


@pytest.mark.parametrize("mode", [*UNIQ, M.SCALE_SOURCE_CARDINALITY])
def test_at10_a_surviving_row_keeps_its_slot_alone_or_with_duplicates(mode):
    pins = {"A": 5, "B": 2}
    scale = 2.0
    both = _run(POOL, ["A", "B", "A"], pins, mode, scale)
    swapped = _run(POOL, ["B", "A", "B", "A"], pins, mode, scale)
    assert both.tolist()[0] == both.tolist()[2]
    assert swapped.tolist()[1] == both.tolist()[0]
    assert swapped.tolist()[0] == both.tolist()[1]
    if mode == M.SCALE_SOURCE_CARDINALITY:
        assert both.tolist()[:2] == ["p5", "p2"]


def test_at10_scale_below_one_with_a_shared_slot_keeps_that_slot():
    got = _run(POOL, ["A", "B", "A"], {"A": 5, "B": 5}, M.SCALE_SOURCE_CARDINALITY, 0.5)
    assert got.tolist() == ["p5", "p5", "p5"]


def test_at11_scale_half_over_a_repeating_pool_draws_from_the_pool_values_only():
    pool = ["A", "A", "B", "B"]
    keys = [f"k{i}" for i in range(8)]
    pins = {k: 0 if i % 2 else 2 for i, k in enumerate(keys)}
    got = _run(pool, keys, pins, M.SCALE_SOURCE_CARDINALITY, 0.5)
    assert set(got.tolist()) <= {"A", "B"}
    again = _run(pool, keys[::-1], pins, M.SCALE_SOURCE_CARDINALITY, 0.5)
    assert dict(zip(keys, got.tolist(), strict=True)) == dict(
        zip(keys[::-1], again.tolist(), strict=True)
    )


def test_at11_scale_below_one_refuses_when_the_draws_exceed_the_target():
    pool = [f"p{i}" for i in range(8)]
    keys = [f"k{i}" for i in range(8)]
    with pytest.raises(GenerationError) as info:
        _run(pool, keys, {k: i for i, k in enumerate(keys)}, M.SCALE_SOURCE_CARDINALITY, 0.5)
    assert info.value.code == "uniqueness_impossible"


@pytest.mark.parametrize("mode", [*UNIQ, M.SCALE_SOURCE_CARDINALITY])
def test_at11_empty_all_null_and_empty_pool(mode):
    assert _run(POOL, [], {}, mode).tolist() == []
    assert _run(POOL, [None, None], {}, mode).isna().all()
    with pytest.raises(GenerationError):
        _run([], ["A"], {"A": 0}, mode)


@pytest.mark.parametrize("mode", UNIQ)
def test_at9_two_keys_fit_two_pool_values_and_a_third_refuses(mode):
    pool = ["x", "y"]
    pins = {"A": 0, "B": 1}
    got = _run(pool, ["A", "B", "A", "B"], pins, mode).tolist()
    assert got[0] == got[2] and got[1] == got[3] and got[0] != got[1]
    shared = _run(pool, ["A", "B"], {"A": 0, "B": 0}, mode).tolist()
    assert sorted(shared) == ["x", "y"]
    with pytest.raises(GenerationError) as info:
        _run(pool, ["A", "B", "C"], {**pins, "C": 0}, mode)
    assert info.value.code == "uniqueness_impossible"
