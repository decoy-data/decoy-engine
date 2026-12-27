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
    source = b"\xff\x10faker/one-to-one-order/v1" + _frame(NS) + kb
    return derive(KEY, ORDER_NAMESPACE, source), kb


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
    slots, steps, stuck = _place_ordered(order, homes.tolist(), np.arange(k, dtype=np.intp), k)
    assert stuck is None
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


# --- NO-OWN-VALUE S1: forbidden pool values per key (plan 4.4) -------------------------------


def tag_order(kb: list[bytes]) -> list[int]:
    return sorted(range(len(kb)), key=lambda i: tag(kb[i]))


def forb_list(kb, forb_by_key):
    return [forb_by_key.get(b, []) for b in kb]


def oracle(kb, ids, homes, forb_by_key):
    """Scalar reference: tag order, cyclic walk, skip claimed and forbidden values, then swap."""
    ids = list(ids)
    m = len(ids)
    claimed: set[int] = set()
    slots: dict[int, int] = {}
    placed: list[int] = []

    def forb(i):
        return set(forb_by_key.get(kb[i], []))

    def walk(i):
        for d in range(m):
            s = (int(homes[i]) + d) % m
            if ids[s] not in claimed and ids[s] not in forb(i):
                return s
        return None

    for i in tag_order(kb):
        s = walk(i)
        if s is None:
            for u in reversed(placed):
                if ids[slots[u]] in forb(i):
                    continue
                new = walk(u)
                if new is None:
                    continue
                old, slots[u] = slots[u], new
                claimed.add(ids[new])
                s = old
                break
            else:
                return None
        else:
            claimed.add(ids[s])
        slots[i] = s
        placed.append(i)
    return [slots[i] for i in range(len(kb))]


def a_forbids(rng, kb, values, share):
    """A random forbidden map that satisfies assumption A: a partial injection key to value."""
    chosen = rng.sample(range(len(kb)), int(len(kb) * share))
    vals = rng.sample(list(values), len(chosen))
    return {kb[i]: [v] for i, v in zip(chosen, vals, strict=True)}


@pytest.mark.parametrize(
    "k,n,share", [(20, 200, 0.5), (100, 200, 0.5), (60, 60, 1.0), (60, 60, 0.5)]
)
def test_forbidden_values_are_never_given_and_the_map_is_one_to_one_and_order_free(k, n, share):
    rng = random.Random(k * 1000 + n)
    values = [v * 7 + 3 for v in range(n)]
    ids = np.array(values + values[: n // 2])  # some values sit in two raw slots
    kb = keys(k)
    fb = a_forbids(rng, kb, values, share)
    got = place_one_to_one(KEY, NS, kb, homes_for(kb, len(ids)), ids, forb_list(kb, fb))
    delivered = ids[got].tolist()
    assert len(set(delivered)) == k
    assert all(d not in fb.get(b, []) for b, d in zip(kb, delivered, strict=True))
    assert got.tolist() == oracle(kb, ids, homes_for(kb, len(ids)), fb)
    for seed in range(3):
        order = kb[:]
        random.Random(seed).shuffle(order)
        again = place_one_to_one(
            KEY, NS, order, homes_for(order, len(ids)), ids, forb_list(order, fb)
        )
        assert dict(zip(order, again.tolist(), strict=True)) == dict(
            zip(kb, got.tolist(), strict=True)
        )


def test_pool_with_two_spellings_swaps_the_earlier_key_to_a_free_alias():
    # pool "1", "1.0", "2", "3" as ids 0..3. The two keys before the third claim "2" and "3".
    ids = np.arange(4)
    kb = [b"alpha", b"beta", b"gamma"]
    first, second, third = sorted(kb, key=tag)
    homes = {first: 2, second: 3, third: 0}
    fb = {third: [0, 1]}  # "1" may take neither alias
    args = (kb, ids, np.array([homes[b] for b in kb]), fb)
    expected = {first: 2, second: 0, third: 3}  # second moves to its walk's first free slot
    for order in (kb, kb[::-1]):
        got = place_one_to_one(
            KEY,
            NS,
            order,
            np.array([homes[b] for b in order]),
            ids,
            forb_list(order, fb),
        )
        assert dict(zip(order, got.tolist(), strict=True)) == expected
    assert oracle(*args) == [expected[b] for b in kb]
    delivered = {b: int(ids[s]) for b, s in expected.items()}
    assert len(set(delivered.values())) == 3
    assert delivered[third] not in fb[third]


def test_empty_forbidden_lists_leave_the_result_unchanged():
    kb = keys(300)
    ids = np.arange(320)
    homes = homes_for(kb, 320)
    plain = place_one_to_one(KEY, NS, kb, homes, ids)
    assert place_one_to_one(KEY, NS, kb, homes, ids, [[] for _ in kb]).tolist() == plain.tolist()
    assert place_one_to_one(KEY, NS, kb, homes, ids, None).tolist() == plain.tolist()
    # a forbidden id that is not in the pool forbids nothing
    off_pool = [[10_000] for _ in kb]
    assert place_one_to_one(KEY, NS, kb, homes, ids, off_pool).tolist() == plain.tolist()


def test_a_key_with_an_allowed_free_home_keeps_it_and_a_skipped_slot_stays_free():
    ids = np.arange(4)
    kb = [b"alpha", b"beta", b"gamma"]
    a, b, c = sorted(kb, key=tag)
    homes = {a: 0, b: 0, c: 1}
    fb = {b: [1], c: [3]}  # b walks past slot 1; c's home value 1 is allowed
    got = place_one_to_one(KEY, NS, kb, np.array([homes[x] for x in kb]), ids, forb_list(kb, fb))
    slots = dict(zip(kb, got.tolist(), strict=True))
    assert slots[a] == 0  # home allowed and unclaimed
    assert slots[b] == 2  # slot 0 claimed, slot 1 forbidden for b, slot 2 free
    assert slots[c] == 1  # the slot b skipped is still free and is c's home


def test_last_key_with_only_its_own_value_left_swaps_with_the_key_before_it():
    n = 3
    ids = np.arange(n)
    kb = [b"alpha", b"beta", b"gamma"]
    a, b, c = sorted(kb, key=tag)
    homes = {a: 0, b: 1, c: 2}
    fb = {c: [2]}  # only value 2 is left for c, and it is c's own
    got = place_one_to_one(KEY, NS, kb, np.array([homes[x] for x in kb]), ids, forb_list(kb, fb))
    slots = dict(zip(kb, got.tolist(), strict=True))
    # expected from tag order by hand: a=0, b=1 claimed; c fails; b is the key before it, it moves
    # to the only free slot 2, and c takes b's old slot 1
    assert (slots[a], slots[b], slots[c]) == (0, 2, 1)
    assert oracle(kb, ids, np.array([homes[x] for x in kb]), fb) == [slots[x] for x in kb]


def test_one_key_one_value_forbidden_refuses_with_counts_and_no_value():
    ids = np.array([900_001])
    with pytest.raises(GenerationError) as exc:
        place_one_to_one(KEY, NS, keys(1), np.array([0]), ids, [[900_001]], table="t", column="c")
    assert exc.value.code == "uniqueness_impossible"
    text = str(exc.value)
    assert "t.c" in text and "needs 1" in text and "only 0" in text
    assert "900001" not in text and "900,001" not in text


def test_two_keys_forbidden_the_same_last_value_refuse():
    ids = np.array([900_001, 900_002])
    kb = [b"alpha", b"beta"]
    with pytest.raises(GenerationError) as exc:
        place_one_to_one(
            KEY, NS, kb, np.array([0, 0]), ids, [[900_002], [900_002]], table="t", column="c"
        )
    assert exc.value.code == "uniqueness_impossible"
    assert "900002" not in str(exc.value)
    assert "needs 2" in str(exc.value)


def test_a_swap_never_hands_a_key_a_value_it_forbids():
    # b forbids both values, so a can move but a's old value is forbidden for b: refuse
    ids = np.array([5, 6])
    kb = [b"alpha", b"beta"]
    a, b = sorted(kb, key=tag)
    fb = {b: [5, 6]}
    with pytest.raises(GenerationError) as exc:
        place_one_to_one(
            KEY,
            NS,
            kb,
            np.array([0, 0]),
            ids,
            forb_list(kb, fb),
        )
    assert exc.value.code == "uniqueness_impossible"


def test_bad_forbidden_shapes_are_refused_without_echoing_values():
    ids = np.arange(5)
    with pytest.raises(ValueError, match="equal-length"):
        place_one_to_one(KEY, NS, keys(2), np.array([0, 1]), ids, [[1]])
    with pytest.raises(ValueError, match="integers"):
        place_one_to_one(KEY, NS, keys(1), np.array([0]), ids, [["secret-value"]])


def test_full_load_where_every_key_is_forbidden_its_home_value_stays_in_a_step_budget():
    k = 100_000
    kb = keys(k)
    homes = list(range(k))  # key i homes on slot i, which holds value i
    forbidden = [frozenset({i}) for i in range(k)]
    order = sorted(range(k), key=lambda i: tag(kb[i]))
    slots, steps, stuck = _place_ordered(order, homes, np.arange(k, dtype=np.intp), k, forbidden)
    assert len(set(slots)) == k
    assert stuck is None
    assert all(s != i for i, s in enumerate(slots))
    assert steps <= 12 * k


def test_a_large_uint64_forbidden_id_is_matched_exactly() -> None:
    # uint64 pool ids against int64 forbidden ids must not round through float64.
    n = 2**53
    pool = np.array([n, n + 1], dtype=np.uint64)
    slots = place_one_to_one(bytes(range(32)), "t.c|faker|name", [b"k"], [1], pool, [[n + 1]])
    assert slots.tolist() == [0]


@pytest.mark.parametrize("bad", [True, np.timedelta64(1, "ns"), 1.0, "1"])
def test_a_forbidden_id_that_is_not_an_integer_is_refused(bad: object) -> None:
    with pytest.raises(ValueError, match="forbidden ids must be integers"):
        place_one_to_one(bytes(range(32)), "t.c|faker|name", [b"k"], [1], [0, 1], [[bad]])


def test_an_off_pool_python_int_above_uint64_forbids_nothing() -> None:
    plain = place_one_to_one(bytes(range(32)), "t.c|faker|name", [b"k"], [1], [0, 1])
    slots = place_one_to_one(bytes(range(32)), "t.c|faker|name", [b"k"], [1], [0, 1], [[2**64]])
    assert slots.tolist() == plain.tolist()
