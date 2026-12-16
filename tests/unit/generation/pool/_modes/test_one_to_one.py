"""MASK-VALUE-KEYED S2b: keyed one-to-one placement (plan 4.1 and 7.1)."""

from __future__ import annotations

import random

import numpy as np
import pytest

from decoy_engine.determinism._derive import derive, derive_index
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._modes._one_to_one import (
    ORDER_NAMESPACE,
    _frame,
    _place_ordered,
    place_one_to_one,
)

KEY = bytes(range(32))
NS = "t.c|faker|name"


def keys(k: int, tag: str = "v") -> list[bytes]:
    return [f"{tag}{i}".encode() for i in range(k)]


def homes_for(kb: list[bytes], m: int, key: bytes = KEY) -> np.ndarray:
    return np.array([derive_index(key, NS, b, pool_size=m) for b in kb], dtype=np.int64)


def tag(kb: bytes) -> tuple[bytes, bytes]:
    return derive(KEY, ORDER_NAMESPACE, _frame(NS) + kb), kb


def run(kb, ids, homes=None, **kw):
    ids = np.asarray(ids)
    homes = homes_for(kb, len(ids)) if homes is None else homes
    return place_one_to_one(KEY, NS, kb, homes, ids, **kw)


@pytest.mark.parametrize("k,m", [(50, 5000), (500, 1000), (1000, 1000)])
def test_result_is_one_to_one_at_low_half_and_full_load(k, m):
    slots = run(keys(k), np.arange(m))
    assert len(set(slots.tolist())) == k


def test_any_input_order_gives_the_same_map():
    kb = keys(300)
    ids = np.arange(320)
    base = dict(zip(kb, run(kb, ids).tolist(), strict=True))
    for seed in range(3):
        shuffled = kb[:]
        random.Random(seed).shuffle(shuffled)
        got = dict(zip(shuffled, run(shuffled, ids).tolist(), strict=True))
        assert got == base


def test_free_home_slot_equals_the_reuse_slot():
    kb = keys(20)
    m = 100_000
    homes = homes_for(kb, m)
    assert len(set(homes.tolist())) == len(kb)  # no collisions at this load
    assert run(kb, np.arange(m)).tolist() == homes.tolist()


def test_collision_winner_is_first_in_tag_order_and_loser_takes_next_slot():
    a, b = b"alpha", b"beta"
    first, second = sorted([a, b], key=tag)
    homes = np.array([7, 7], dtype=np.int64)
    got = dict(zip([a, b], run([a, b], np.arange(20), homes).tolist(), strict=True))
    assert got[first] == 7
    assert got[second] == 8


def test_walk_wraps_past_the_last_slot():
    a, b = b"alpha", b"beta"
    first, second = sorted([a, b], key=tag)
    got = dict(zip([a, b], run([a, b], np.arange(10), np.array([9, 9])).tolist(), strict=True))
    assert (got[first], got[second]) == (9, 0)


def test_duplicate_pool_values_are_never_shared_and_free_homes_match_reuse():
    m = 400
    ids = np.array([i % 150 for i in range(m)])  # 150 distinct values on 400 raw slots
    kb = keys(140)
    homes = homes_for(kb, m)
    slots = run(kb, ids, homes)
    delivered = ids[slots]
    assert len(set(delivered.tolist())) == len(kb)
    # a value whose home pool value no earlier value claimed keeps its home slot
    claimed: set[int] = set()
    for i in sorted(range(len(kb)), key=lambda i: tag(kb[i])):
        if int(ids[homes[i]]) not in claimed:
            assert slots[i] == homes[i]
        claimed.add(int(ids[slots[i]]))


def test_a_claimed_pool_value_blocks_all_of_its_raw_slots():
    # slots 0 and 2 hold value 0; value 1 sits at 1; value 2 at 3
    ids = np.array([0, 1, 0, 2])
    a, b = b"alpha", b"beta"
    first, second = sorted([a, b], key=tag)
    # the first value takes slot 0 (value 0); the second homes on slot 2 (value 0, claimed)
    homes = {first: 0, second: 2}
    slots = run([a, b], ids, np.array([homes[a], homes[b]]))
    got = dict(zip([a, b], slots.tolist(), strict=True))
    assert got[first] == 0
    assert got[second] == 3  # not slot 2, not slot 0; slot 3 is the next unclaimed value


def test_more_values_than_distinct_pool_values_refuses_even_with_spare_slots():
    ids = np.array([i % 10 for i in range(100)])
    with pytest.raises(GenerationError) as exc:
        run(keys(11), ids, table="t", column="c", mode="unique")
    assert exc.value.code == "uniqueness_impossible"
    assert "t.c" in str(exc.value)
    assert "11" in str(exc.value) and "10" in str(exc.value)


def test_exactly_as_many_values_as_pool_values_uses_each_once():
    ids = np.array([i % 10 for i in range(100)])
    slots = run(keys(10), ids)
    assert sorted(ids[slots].tolist()) == list(range(10))


def test_empty_set_returns_nothing_even_on_an_empty_pool():
    assert run([], np.arange(5)).size == 0
    assert run([], np.array([], dtype=np.int64), np.array([], dtype=np.int64)).size == 0


def test_bad_shapes_and_homes_are_refused_without_echoing_values():
    with pytest.raises(ValueError, match="equal-length"):
        place_one_to_one(KEY, NS, keys(2), np.array([1]), np.arange(5))
    with pytest.raises(ValueError, match="outside the pool"):
        place_one_to_one(KEY, NS, keys(1), np.array([5]), np.arange(5))
    with pytest.raises(ValueError, match="integer"):
        place_one_to_one(KEY, NS, keys(1), np.array([0]), np.array(["x", "y"]))


def test_full_load_of_100k_values_stays_within_a_fixed_step_budget():
    k = 100_000
    kb = keys(k)
    homes = homes_for(kb, k)
    order = sorted(range(k), key=lambda i: tag(kb[i]))
    slots, steps = _place_ordered(order, homes.tolist(), np.arange(k, dtype=np.intp), k)
    assert len(set(slots)) == k
    assert steps <= 12 * k


def test_the_key_is_absent_from_every_raised_error():
    marker = b"KEY-MARKER-0123456789abcdef-----"
    assert len(marker) == 32
    for call in (
        lambda: place_one_to_one(marker, NS, keys(3), np.array([0, 1, 2]), np.array([0, 0])),
        lambda: place_one_to_one(marker, "", keys(1), np.array([0]), np.arange(3)),
        lambda: place_one_to_one(marker[:5], NS, keys(1), np.array([0]), np.arange(3)),
        lambda: place_one_to_one(marker, NS, keys(1), np.array([9]), np.arange(3)),
    ):
        with pytest.raises(Exception) as exc:
            call()
        text = repr(exc.value) + str(exc.value)
        assert "KEY-MARKER" not in text
        assert marker.hex() not in text
        # frames of the code under test must not hold the key once the error is out
        for entry in exc.traceback:
            if "decoy_engine" in str(entry.path):
                held = [v for v in entry.frame.f_locals.values() if isinstance(v, bytes)]
                assert marker not in held


def test_a_different_key_changes_the_map_and_the_same_key_repeats_it():
    kb = keys(200)
    ids = np.arange(200)
    one = place_one_to_one(KEY, NS, kb, homes_for(kb, 200), ids)
    again = place_one_to_one(KEY, NS, kb, homes_for(kb, 200), ids)
    other_key = bytes(reversed(KEY))
    other = place_one_to_one(other_key, NS, kb, homes_for(kb, 200, other_key), ids)
    assert one.tolist() == again.tolist()
    assert one.tolist() != other.tolist()
