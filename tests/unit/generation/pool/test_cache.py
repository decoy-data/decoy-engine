"""PoolCache bytes-bounded LRU tests (S5 spec §4)."""

from __future__ import annotations

import dataclasses
import itertools
import struct
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.generation.pool import (
    ComputedDrawSpec,
    DrawRefusal,
    PoolCache,
    PoolCapacityError,
    ValuePool,
    own_value_ready,
    parse_computed_draw,
)
from decoy_engine.generation.pool import _cache as cache_module
from decoy_engine.generation.pool._computed_draw import _parse_core, _parse_memoized
from decoy_engine.generation.pool._value_pool import measured_pool_bytes


class MyInt(int):
    """An int subclass: a key built from its value would alias it with the plain int."""


class MyList(list):
    """A list subclass: not an exact list, so it is not keyed."""


def _make_pool(provider: str, size: int, seed: bytes = b"\x00" * 8) -> ValuePool:
    return ValuePool(
        values=np.array(["x" * 100] * size, dtype=object),
        provider=provider,
        locale="en_US",
        config_hash="abc",
        seed=seed,
        size=size,
        build_time_ms=1.0,
        backend_type="faker",
        backend_version="25.4.0",
        distinct_count=size,
    )


class TestGetPut:
    def test_get_miss_returns_none(self) -> None:
        cache = PoolCache(max_bytes=10_000_000)
        assert cache.get(("p", "l", "c", b"\x00" * 8, 10)) is None
        assert cache.stats().misses == 1

    def test_put_then_get_hit(self) -> None:
        cache = PoolCache(max_bytes=10_000_000)
        pool = _make_pool("p", 5)
        cache.put(pool)
        retrieved = cache.get(pool.identity)
        assert retrieved is pool
        assert cache.stats().hits == 1


class TestEviction:
    def test_lru_eviction_when_over_budget(self) -> None:
        cache = PoolCache(max_bytes=10_000)
        # Each pool measures 628 bytes (4 entries x (49 + 100 + 8)).
        for i in range(5):
            cache.put(_make_pool(f"p{i}", 4, seed=bytes([i] * 8)))
        # Should have evicted some; cache stays within budget.
        assert cache.stats().bytes_used <= 10_000

    def test_pool_larger_than_budget_raises(self) -> None:
        cache = PoolCache(max_bytes=100)  # tiny budget
        big_pool = _make_pool("p", 1000)
        with pytest.raises(PoolCapacityError) as excinfo:
            cache.put(big_pool)
        assert excinfo.value.code == "pool_exceeds_cache_budget"

    def test_the_budget_error_text_is_value_free_and_keeps_the_counts_as_attributes(self) -> None:
        cache = PoolCache(max_bytes=100)
        big_pool = _make_pool("secretprovider", 1000)
        with pytest.raises(PoolCapacityError) as excinfo:
            cache.put(big_pool)
        text = str(excinfo.value)
        assert "secretprovider" not in text
        assert str(excinfo.value.pool_bytes) not in text
        assert str(excinfo.value.max_bytes) not in text
        assert not any(ch.isdigit() for ch in text.replace("pool_exceeds_cache_budget", ""))
        assert excinfo.value.max_bytes == 100
        assert excinfo.value.pool_bytes == measured_pool_bytes(big_pool)

    def test_eviction_counter_increments(self) -> None:
        cache = PoolCache(max_bytes=2000)
        cache.put(_make_pool("a", 4, seed=b"\x01" * 8))  # 628 bytes
        cache.put(_make_pool("b", 4, seed=b"\x02" * 8))
        cache.put(_make_pool("c", 4, seed=b"\x03" * 8))
        cache.put(_make_pool("d", 4, seed=b"\x04" * 8))
        cache.put(_make_pool("e", 4, seed=b"\x05" * 8))  # forces evictions
        # At least one eviction happened.
        assert cache.stats().evictions >= 1


class TestStats:
    def test_hit_miss_tracking(self) -> None:
        cache = PoolCache(max_bytes=10_000_000)
        pool = _make_pool("p", 5)
        cache.put(pool)
        cache.get(pool.identity)
        cache.get(("nope", "l", "c", b"\x00" * 8, 5))
        s = cache.stats()
        assert s.hits == 1
        assert s.misses == 1
        assert s.entries == 1
        assert s.bytes_capacity == 10_000_000


class TestQualityWarnings:
    """NF5: the QualityWarning event type and the _DOMINATE_THRESHOLD constant
    were both dead (zero construction sites). PoolCache.put now emits a
    pool_dominates_cache warning when a single pool exceeds 25% of the budget;
    S10 reads cache.warnings() into the manifest quality_summary (R14)."""

    def test_dominating_pool_emits_warning(self) -> None:
        cache = PoolCache(max_bytes=2000)
        cache.put(_make_pool("p", 4))  # 628 measured bytes > 25% of 2000
        warns = cache.warnings()
        assert len(warns) == 1
        assert warns[0].code == "pool_dominates_cache"
        assert warns[0].provider == "p"
        assert warns[0].detail["pool_bytes"] > warns[0].detail["cache_bytes_capacity"] * 0.25

    def test_small_pool_emits_no_warning(self) -> None:
        cache = PoolCache(max_bytes=10_000_000)
        cache.put(_make_pool("p", 4))  # 628 bytes, far below 25%
        assert cache.warnings() == ()

    def test_clear_resets_warnings(self) -> None:
        cache = PoolCache(max_bytes=2000)
        cache.put(_make_pool("p", 4))
        assert cache.warnings()
        cache.clear()
        assert cache.warnings() == ()


class TestLruOrdering:
    def test_recent_access_moves_to_end(self) -> None:
        """Per S5 spec §4: LRU on identity tuple via move_to_end on get."""
        a = _make_pool("a", 4, seed=b"\x01" * 8)
        b = _make_pool("b", 4, seed=b"\x02" * 8)
        c = _make_pool("c", 4, seed=b"\x03" * 8)
        own_value_ready(a)
        charge = measured_pool_bytes(a)  # the same for all three: one shape, with its index
        # Room for two pools, not three.
        cache = PoolCache(max_bytes=2 * charge + charge // 2)
        cache.put(a)
        cache.put(b)
        # Access a to make it MRU; then add c, which evicts the LRU entry (b), not a.
        assert cache.get(a.identity) is a
        cache.put(c)
        assert cache.get(b.identity) is None
        assert cache.get(a.identity) is a
        assert cache.get(c.identity) is c
        assert cache.stats().evictions == 1


def test_the_cache_limit_counts_the_retained_arrow_buffers() -> None:
    import pyarrow as pa

    words = [f"w{i:05d}" for i in range(1_000)]
    objects = np.array(words, dtype=object)
    arrow = pa.array(words)

    def pool(tag: str, *, retained: bool = True) -> ValuePool:
        return ValuePool(
            values=objects,
            provider=tag,
            locale="en_US",
            config_hash="",
            seed=b"\x01" * 8,
            size=len(words),
            build_time_ms=0.0,
            backend_type="faker",
            backend_version="x",
            distinct_count=len(words),
            arrow=arrow if retained else None,
        )

    one = measured_pool_bytes(pool("a"))
    object_only = measured_pool_bytes(pool("a", retained=False))
    assert one == object_only + arrow.get_total_buffer_size()
    # The cache also charges the own-value index of each pool it admits.
    indexed = pool("a")
    own_value_ready(indexed)
    index = measured_pool_bytes(indexed) - one
    assert index > 0
    # Room for two pools if the Arrow form were free, but not once it is counted.
    cache = PoolCache(max_bytes=2 * (object_only + index) + arrow.get_total_buffer_size())
    cache.put(pool("a"))
    cache.put(pool("b"))
    assert cache.get(pool("a").identity) is None
    assert cache.stats().bytes_used == one + index


@pytest.mark.serial
def test_a_one_value_slice_of_a_large_buffer_counts_the_buffer_it_keeps() -> None:
    import pyarrow as pa

    big = pa.array([f"{i:08d}" + "x" * 120 for i in range(10_000)])
    sliced = big.slice(5, 1)
    assert sliced.nbytes < 200  # the logical size the old measure used
    pool = ValuePool(
        values=np.array([sliced[0].as_py()], dtype=object),
        provider="p",
        locale="en_US",
        config_hash="",
        seed=b"\x01" * 8,
        size=1,
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="x",
        distinct_count=1,
        arrow=sliced,
    )
    assert measured_pool_bytes(pool) > 1_000_000
    cache = PoolCache(max_bytes=64 * 1024)
    with pytest.raises(PoolCapacityError):
        cache.put(pool)


def test_an_ipc_read_pool_counts_the_message_body_it_keeps_alive() -> None:
    """V1-3: an IPC-read one-value column holds the whole record batch body, ~1 MB, while
    its own buffers report a few bytes."""
    import pyarrow as pa

    batch = pa.record_batch(
        {"v": pa.array(["a"]), "wide": pa.array([b"x" * (1 << 20)], type=pa.binary())}
    )
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, batch.schema) as writer:
        writer.write_batch(batch)
    message = sink.getvalue()
    arrow = pa.ipc.open_stream(message).read_next_batch().column("v")
    assert arrow.get_total_buffer_size() < 1024
    objects = np.array(["a"], dtype=object)

    def pool(retained: bool) -> ValuePool:
        return ValuePool(
            values=objects,
            provider="p",
            locale="en_US",
            config_hash="",
            seed=b"\x01" * 8,
            size=1,
            build_time_ms=0.0,
            backend_type="faker",
            backend_version="x",
            distinct_count=1,
            arrow=arrow if retained else None,
        )

    object_only = measured_pool_bytes(pool(retained=False))
    assert measured_pool_bytes(pool(retained=True)) >= object_only + (1 << 20)
    # Room for the object form and the column's own buffers, not for the body behind them.
    with pytest.raises(PoolCapacityError):
        PoolCache(max_bytes=object_only + 64 * 1024).put(pool(retained=True))


# -- NO-OWN-VALUE S2-cache: the own-value index is counted, stored and charged once -------------


def _words(tag: str, n: int) -> ValuePool:
    """A pool of `n` distinct names, so every slot has its own key."""
    return ValuePool(
        values=np.array([f"{tag}{i}name" for i in range(n)], dtype=object),
        provider=tag,
        locale="en_US",
        config_hash="",
        seed=b"\x07" * 8,
        size=n,
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="x",
        distinct_count=n,
    )


def _independent_index_bytes(pool: ValuePool) -> int:
    """Storage the prepared index keeps for a pool of distinct non-numeric names, summed from
    the objects it holds with `sys.getsizeof` and numpy sizes, not through `retained_bytes`.

    The name strings are the pool's own objects and are already charged to the pool. Their keys
    are new strings: the folded spelling of each name."""
    prepared = pool.own_value_set
    assert prepared is not None
    n = len(pool.values)
    header = sys.getsizeof(np.empty(0, dtype=np.int64))
    column = 8 * n + pd.RangeIndex(n).memory_usage(deep=False)
    shells = sys.getsizeof(prepared) + sys.getsizeof(prepared.domain)
    lists = sys.getsizeof(prepared.labels) + sys.getsizeof(prepared.domain.keys)
    slot_arrays = sys.getsizeof(prepared.domain.slots) + n * (8 + header)
    ordinals = {id(at): at for at in prepared.key_order.values()}
    ordinal_bytes = sum(sys.getsizeof(at) for at in ordinals.values())
    key_payload = sum(sys.getsizeof(key) for key in prepared.domain.keys)
    # The keys again as one Arrow text array (offsets, then the UTF-8 bytes), for the bulk check.
    arrow_keys = 4 * (n + 1) + sum(len(key.encode()) for key in prepared.domain.keys)
    return int(
        column
        + key_payload
        + arrow_keys
        + shells
        + lists
        + slot_arrays
        + sys.getsizeof(prepared.key_order)
        + ordinal_bytes
        + 8 * n
        + header
    )


class _OneMeasurePerCharge:
    """Stand-in for the cache's measure: the first call per pool object gives the true size, every
    later call for that object gives a different number. A cache that measured again to give a
    charge back would get the wrong number."""

    def __init__(self) -> None:
        self.calls: dict[int, int] = {}

    def __call__(self, pool: ValuePool) -> int:
        seen = self.calls.get(id(pool), 0)
        self.calls[id(pool)] = seen + 1
        return measured_pool_bytes(pool) + 1_000 * seen


class TestOwnValueIndexCharge:
    def test_put_attaches_the_index_once_and_charges_it(self) -> None:
        pool = _words("a", 12)
        assert pool.own_value_set is None
        bare = measured_pool_bytes(pool)
        cache = PoolCache(max_bytes=10_000_000)
        cache.put(pool)
        prepared = pool.own_value_set
        assert prepared is not None
        assert cache.get(pool.identity) is pool
        assert cache.stats().bytes_used == bare + _independent_index_bytes(pool)
        assert measured_pool_bytes(pool) == cache.stats().bytes_used
        # A second put of the same object keeps the one set.
        cache.put(pool)
        assert pool.own_value_set is prepared
        assert cache.stats().bytes_used == bare + _independent_index_bytes(pool)

    def test_the_prepared_size_is_stable_after_a_draw(self) -> None:
        from decoy_engine.generation.pool import keyed_slots

        pool = _words("a", 12)
        PoolCache(max_bytes=10_000_000).put(pool)
        prepared = pool.own_value_set
        assert prepared is not None
        before = (prepared.retained_bytes(), measured_pool_bytes(pool))
        source = pd.Series([pool.values[3], "someone else", "another"])
        keyed_slots(
            source,
            prepared,
            draw=lambda pos, _suffix, size: (pos * 5) % size,
            table="t",
            column="c",
        )
        assert (prepared.retained_bytes(), measured_pool_bytes(pool)) == before

    def test_a_copy_of_a_pool_starts_without_the_index(self) -> None:
        pool = _words("a", 6)
        PoolCache(max_bytes=10_000_000).put(pool)
        assert pool.own_value_set is not None
        assert dataclasses.replace(pool, values=pool.values[::-1].copy()).own_value_set is None

    def test_every_charge_is_the_one_admission_measure(self, monkeypatch) -> None:
        measure = _OneMeasurePerCharge()
        monkeypatch.setattr(cache_module, "measured_pool_bytes", measure)
        a, a2, b = _words("a", 12), _words("a", 12), _words("b", 12)
        # Same identity as `a`, different values and a different charge.
        a2 = dataclasses.replace(
            a2, values=np.array([f"longer-{i}-longer-name" for i in range(12)], dtype=object)
        )
        assert a2.identity == a.identity
        charge = {}
        for pool in (a, a2, b):
            own_value_ready(pool)
            charge[id(pool)] = measured_pool_bytes(pool)
        assert len({charge[id(a)], charge[id(a2)]}) == 2
        # Room for a2 alone or b alone, never both.
        cache = PoolCache(max_bytes=charge[id(a2)] + charge[id(b)] - 1)

        cache.put(a)
        assert cache.stats().bytes_used == charge[id(a)]
        cache.put(a2)  # replaces `a`: gives back `a`'s stored charge
        assert cache.get(a.identity) is a2
        assert cache.stats().entries == 1
        assert cache.stats().bytes_used == charge[id(a2)]

        cache.put(b)  # does not fit beside `a2`: evicts it and gives back its stored charge
        stats = cache.stats()
        assert (stats.entries, stats.evictions) == (1, 1)
        assert stats.bytes_used == charge[id(b)]
        assert cache.get(a2.identity) is None
        assert cache.get(b.identity) is b
        # Admission measured each candidate once; replacement and eviction measured nothing.
        assert [measure.calls[id(p)] for p in (a, a2, b)] == [1, 1, 1]

        too_big = dataclasses.replace(b, values=np.array(["x" * 200] * 2_000, dtype=object))
        with pytest.raises(PoolCapacityError):
            cache.put(too_big)
        assert cache.get(b.identity) is b
        assert cache.stats().bytes_used == charge[id(b)]
        assert cache.stats().entries == 1

        cache.clear()
        assert (cache.stats().entries, cache.stats().bytes_used) == (0, 0)


# -- NO-OWN-VALUE S2-cache: one spec per typed computed-draw call -------------------------------


def _float_from_bits(bits: str) -> float:
    return struct.unpack(">d", bytes.fromhex(bits))[0]


def _bits_of(value: float) -> str:
    return struct.pack(">d", value).hex()


class TestComputedParseMemo:
    @pytest.fixture(autouse=True)
    def _fresh_memo(self):
        _parse_memoized.cache_clear()
        yield
        _parse_memoized.cache_clear()

    def test_equal_calls_share_one_spec_and_one_value_set(self) -> None:
        first = parse_computed_draw("mask", "random_choice", {"elements": ["a", "b", "c"]})
        again = parse_computed_draw("mask", "random_choice", {"elements": ["a", "b", "c"]})
        assert isinstance(first, ComputedDrawSpec)
        assert again is first
        assert first.value_set is again.value_set
        # A tuple is a different argument from a list, and a reordered mapping is the same one.
        assert (
            parse_computed_draw("mask", "random_choice", {"elements": ("a", "b", "c")}) is not first
        )
        low = parse_computed_draw("mask", "random_int_range", {"min": 1, "max": 5, "step": 2})
        assert (
            parse_computed_draw("mask", "random_int_range", {"step": 2, "max": 5, "min": 1}) is low
        )
        # None is the empty mapping.
        assert parse_computed_draw("mask", "random_choice", None) is parse_computed_draw(
            "mask", "random_choice", {}
        )

    @pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
    def test_int_bool_and_float_elements_stay_three_specs(self, order) -> None:
        variants = [[1, 0], [True, False], [1.0, 0.0]]
        specs = {}
        for at in order:
            specs[at] = parse_computed_draw("mask", "random_choice", {"elements": variants[at]})
        for at, spec in specs.items():
            assert isinstance(spec, ComputedDrawSpec)
            assert [type(e) for e in spec.elements] == [type(e) for e in variants[at]]
            assert spec.output_type == pa.array(variants[at]).type
        assert len({id(spec) for spec in specs.values()}) == 3

    @pytest.mark.parametrize("flip", [False, True])
    def test_signed_zero_and_element_order_are_part_of_the_key(self, flip) -> None:
        calls = [[0.0, 1.0], [-0.0, 1.0], [1.0, 0.0]]
        if flip:
            calls.reverse()
        got = [parse_computed_draw("mask", "random_choice", {"elements": c}) for c in calls]
        for spec, wanted in zip(got, calls, strict=True):
            assert isinstance(spec, ComputedDrawSpec)
            assert [_bits_of(e) for e in spec.elements] == [_bits_of(e) for e in wanted]

    @pytest.mark.parametrize("warm_first", [False, True])
    def test_a_bool_bound_refuses_before_and_after_the_int_one_is_cached(self, warm_first) -> None:
        if warm_first:
            assert isinstance(
                parse_computed_draw("mask", "random_int_range", {"min": 1}), ComputedDrawSpec
            )
        for _ in range(2):
            assert parse_computed_draw("mask", "random_int_range", {"min": True}) == DrawRefusal(
                "range"
            )
            assert isinstance(
                parse_computed_draw("mask", "random_int_range", {"min": 1}), ComputedDrawSpec
            )

    @pytest.mark.parametrize("reverse", [False, True])
    def test_nan_payloads_keep_their_exact_bits(self, reverse) -> None:
        payloads = ["7ff8000000000001", "7ff8000000000002", "fff8000000000003"]
        if reverse:
            payloads.reverse()
        for bits in payloads:
            elements = [_float_from_bits(bits), 1.5]
            spec = parse_computed_draw("mask", "random_choice", {"elements": elements})
            assert isinstance(spec, ComputedDrawSpec)
            assert _bits_of(spec.elements[0]) == bits
        # A second pass is served from the memo and still holds the same bits.
        for bits in payloads:
            spec = parse_computed_draw(
                "mask", "random_choice", {"elements": [_float_from_bits(bits), 1.5]}
            )
            assert isinstance(spec, ComputedDrawSpec)
            assert _bits_of(spec.elements[0]) == bits
        assert _parse_memoized.cache_info().hits == len(payloads)

    def test_a_huge_integer_step_is_kept_whole(self) -> None:
        # Over the default 4300-digit limit: a key made by formatting the integer would raise.
        step = 1 << 20000
        args = {"min": 0, "max": 0, "step": step}
        first = parse_computed_draw("mask", "random_int_range", args)
        assert isinstance(first, ComputedDrawSpec)
        assert (first.lo, first.step, first.count) == (0, step, 1)
        assert parse_computed_draw("mask", "random_int_range", dict(args)) is first
        assert (
            parse_computed_draw("mask", "random_int_range", {**args, "step": step + 1}) is not first
        )

    @pytest.mark.parametrize("name", ["random_choice", "random_int_range"])
    @pytest.mark.parametrize("types", [(pa.int32(), pa.int64()), (pa.int64(), pa.int32())])
    def test_the_planned_output_type_is_part_of_the_key(self, name, types) -> None:
        args = {"elements": [1, 2]} if name == "random_choice" else {"min": 1, "max": 2}
        for planned in (*types, *types):
            spec = parse_computed_draw("faker_type", name, args, planned_output_type=planned)
            assert isinstance(spec, ComputedDrawSpec)
            assert spec.output_type == planned
        unplanned = parse_computed_draw("faker_type", name, args)
        assert isinstance(unplanned, ComputedDrawSpec)
        assert unplanned.output_type not in (pa.int32(),)

    def test_the_caller_and_the_name_are_part_of_the_key(self) -> None:
        args = {"elements": ["a", "b"]}
        by_caller = [parse_computed_draw(c, "random_choice", args) for c in ("mask", "provider")]
        assert by_caller[0] is not by_caller[1]
        assert (
            isinstance(by_caller[1], ComputedDrawSpec) and by_caller[1].output_type == pa.string()
        )

    @pytest.mark.parametrize(
        "args",
        [
            {"elements": [object(), "b"]},
            {"elements": [MyInt(1), MyInt(2)]},
            {"elements": [[1, 2], [3]]},
            {"elements": MyList(["a", "b"])},
            {"elements": ["a", "b"], "extra": {"k": 1}},
        ],
    )
    def test_an_argument_the_key_cannot_hold_takes_the_plain_parser(self, args) -> None:
        before = _parse_memoized.cache_info().currsize
        got = parse_computed_draw("mask", "random_choice", args)
        assert got == _parse_core("mask", "random_choice", args, None) or isinstance(
            got, DrawRefusal
        )
        assert parse_computed_draw("mask", "random_choice", args) == got
        assert _parse_memoized.cache_info().currsize == before
        assert _parse_memoized.cache_info().hits == 0

    def test_the_memo_is_bounded(self) -> None:
        assert _parse_memoized.cache_info().maxsize == 256
        for top in range(1, 301):
            assert isinstance(
                parse_computed_draw("mask", "random_int_range", {"min": 0, "max": top}),
                ComputedDrawSpec,
            )
        assert _parse_memoized.cache_info().currsize <= 256


# -- the charge matches the storage the index really holds ----------------------------------------


def _numeric_pool(values: np.ndarray) -> ValuePool:
    return ValuePool(
        values=values,
        provider="n",
        locale="en_US",
        config_hash="",
        seed=b"\x09" * 8,
        size=len(values),
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="x",
        distinct_count=len(set(values.tolist())),
    )


def _int_pool() -> ValuePool:
    # 10,000 distinct keys. Each is a real int object the pool already owns.
    return _numeric_pool(np.array([10_000_000 + i for i in range(10_000)], dtype=object))


def _float_array_pool() -> ValuePool:
    # A raw float64 buffer with 50 distinct values: building the index boxes every element.
    return _numeric_pool((np.arange(10_000) % 50).astype(np.float64) + 0.5)


@pytest.mark.parametrize("make", [_int_pool, _float_array_pool], ids=["int_keys", "numpy_floats"])
def test_the_charge_is_the_storage_the_index_really_holds(make) -> None:
    import gc
    import tracemalloc

    pool = make()
    gc.collect()
    tracemalloc.start()
    try:
        before = tracemalloc.get_traced_memory()[0]
        own_value_ready(pool)
        gc.collect()
        held = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert pool.own_value_set is not None
    charged = pool.own_value_set.retained_bytes()
    # The charge may sit a little above the traced bytes (allocator rounding, shared singletons),
    # never below: a ledger under the real size admits a pool over its allowance.
    assert held * 0.97 <= charged <= held * 1.35, (held, charged)


@pytest.mark.parametrize("make", [_int_pool, _float_array_pool], ids=["int_keys", "numpy_floats"])
def test_the_cache_admits_a_pool_at_its_charge_and_refuses_one_byte_less(make) -> None:
    charge = make()
    own_value_ready(charge)
    exact = measured_pool_bytes(charge)
    PoolCache(max_bytes=exact).put(make())
    with pytest.raises(PoolCapacityError):
        PoolCache(max_bytes=exact - 1).put(make())


# -- an opaque pool is still admitted --------------------------------------------------------------


def _binary_pool() -> ValuePool:
    return ValuePool(
        values=np.array([b"\xff", b"\xfe\x80"], dtype=object),
        provider="bin",
        locale="en_US",
        config_hash="",
        seed=b"\x05" * 8,
        size=2,
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="x",
        distinct_count=2,
    )


class TestOpaquePool:
    def test_put_admits_bytes_that_are_not_text_and_leaves_the_index_unbuilt(self) -> None:
        pool = _binary_pool()
        cache = PoolCache(max_bytes=10_000_000)
        cache.put(pool)
        assert cache.get(pool.identity) is pool
        assert pool.own_value_set is None
        assert cache.stats().bytes_used == measured_pool_bytes(pool)

    def test_the_draw_that_needs_the_index_is_where_it_refuses(self) -> None:
        from decoy_engine.generation.pool import value_set_of
        from decoy_engine.internal.cell_text import UnreadableCellError

        with pytest.raises(UnreadableCellError):
            value_set_of(_binary_pool())

    def test_deterministic_generate_returns_the_bytes_on_the_first_build_and_a_cache_hit(
        self,
    ) -> None:
        from decoy_engine.generation.pool import PoolAdapter, PoolBuilder
        from decoy_engine.providers_v2 import ProviderSpec, get_default_registry

        registry = get_default_registry()

        class _BinaryBuilder(PoolBuilder):
            builds = 0

            def build(self, provider, *, size, job_seed, locale, config, namespace):  # type: ignore[no-untyped-def, override]
                type(self).builds += 1
                name, loc, cfg_hash, seed, n = self.identity_for(
                    provider,
                    size=size,
                    job_seed=job_seed,
                    locale=locale,
                    config=config,
                    namespace=namespace,
                )
                values = np.array([(b"\xff", b"\xfe\x80")[i % 2] for i in range(n)], dtype=object)
                return dataclasses.replace(
                    _binary_pool(),
                    values=values,
                    provider=name,
                    locale=loc,
                    config_hash=cfg_hash,
                    seed=seed,
                    size=n,
                )

        cache = PoolCache(max_bytes=10_000_000)
        adapter = PoolAdapter(
            wrapped=registry.get_adapter("person_email"),
            builder=_BinaryBuilder(registry),
            cache=cache,
        )
        spec = ProviderSpec(
            locale="en_US", deterministic=True, namespace="ns", seed=b"\x00" * 7 + b"\x2a"
        )
        first = adapter.generate("person_email", spec=spec, source_value=b"alice")
        hit = adapter.generate("person_email", spec=spec, source_value=b"alice")
        assert first == hit and first in (b"\xff", b"\xfe\x80")
        assert _BinaryBuilder.builds == 1
        assert cache.stats().hits >= 1
