"""MASK-VALUE-KEYED S2: the keyed cardinality modes over a faker pool (plan 4.1 and 7.1)."""

from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from decoy_engine.determinism._derive import derive_index
from decoy_engine.generation.pool import CardinalityMode, PoolSampler, ValuePool, faker_key_bytes
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._modes import _value_keyed_modes as vk
from decoy_engine.generation.pool._modes._value_keyed_modes import (
    distinct_sources,
    mode_slots,
    scale_target,
)
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.internal.own_value import own_value_rows

KEY = bytes(range(32))
NS = "t.c|faker|name"
M = CardinalityMode


def _real_pool(values: list) -> ValuePool:
    return ValuePool(
        values=np.array(values, dtype=object),
        provider="p",
        locale="en_US",
        config_hash="keyed-modes",
        seed=b"\x00" * 8,
        size=len(values),
        build_time_ms=0.0,
        backend_type="stub",
        backend_version="0",
        distinct_count=len(set(values)),
    )


def _homes(source: pd.Series, size: int) -> np.ndarray:
    return np.array(
        [
            derive_index(KEY, NS, faker_key_bytes(v), pool_size=size)
            for v in source.dropna().unique()
        ]
    )


def _sample(values: list, source: list, mode: M, scale: float = 2.0, key: bytes = KEY) -> pd.Series:
    pool = _real_pool(values)
    return PoolSampler().sample(
        pool,
        len(source),
        mode=mode,
        seed=key,
        source=pd.Series(source),
        namespace=NS,
        deterministic=True,
        scale=scale,
        table="t",
        column="c",
    )


def test_distinct_sources_merges_equal_keys_and_keeps_nulls_positional():
    composed, decomposed = "\u00e9", "e\u0301"  # one NFC key
    d = distinct_sources(pd.Series([composed, None, decomposed, "x", "x"]))
    assert len(d.key_bytes) == 2
    assert d.positions.tolist() == [0, 2, 3, 4]
    assert d.key_bytes == sorted(d.key_bytes)  # a fixed order, whatever the row order
    accent, plain = d.value_of_row.tolist()[0], d.value_of_row.tolist()[2]
    assert d.value_of_row.tolist() == [accent, accent, plain, plain] and accent != plain
    assert [len(x) for x in d.spellings] == [1 if i == accent else 0 for i in range(2)]
    out = d.gather(np.array(["A", "B"], dtype=object))
    assert out.tolist()[0] == "AB"[accent] and out[1] is pd.NA
    assert out.tolist()[2] == "AB"[accent] and out.tolist()[3:] == ["AB"[plain]] * 2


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
        _sample(["a", "a", "b", "b", "c", "c"], ["w", "x", "y", "z"], M.UNIQUE)
    assert info.value.code == "uniqueness_impossible"
    assert "t.c" in str(info.value) and "4" in str(info.value) and "3" in str(info.value)
    assert "'x'" not in str(info.value)


def test_a_pool_that_repeats_values_still_delivers_one_pool_value_per_source():
    out = _sample(["a", "a", "b", "b", "c", "c"], ["x", "y"], M.MATCH_SOURCE_CARDINALITY)
    assert len(set(out)) == 2 and set(out) <= {"a", "b", "c"}


def test_empty_source_and_all_null_source_deliver_nulls_and_an_empty_pool_has_no_alternative():
    assert _sample(["a"], [], M.UNIQUE).empty
    assert _sample(["a"], [None, None], M.UNIQUE).isna().all()
    for mode in ALL_MODES:
        with pytest.raises(GenerationError) as info:
            _sample([], ["x"], mode)
        assert info.value.code == "own_value_no_alternative"


def test_scale_at_or_above_one_uses_the_home_slot_and_refuses_a_shared_value():
    pool = [f"n{i}" for i in range(500)]
    out = _sample(pool, ["a", "b", "a"], M.SCALE_SOURCE_CARDINALITY, scale=2)
    for src, got in zip(["a", "b", "a"], out, strict=True):
        assert got == pool[derive_index(KEY, NS, faker_key_bytes(src), pool_size=500)]
    with pytest.raises(GenerationError) as info:
        _sample(["a", "a", "b", "b"], ["x", "y", "z"], M.SCALE_SOURCE_CARDINALITY, scale=2)
    assert info.value.code == "uniqueness_impossible"


def test_scale_below_one_allows_at_most_the_target_of_drawn_pool_values():
    assert scale_target(8, 0.5) == 4 and scale_target(1, 0.1) == 1
    out = _sample(
        ["A", "A", "B", "B", "C", "C"], [f"s{i}" for i in range(8)], M.SCALE_SOURCE_CARDINALITY, 0.5
    )
    assert set(out) <= {"A", "B", "C"}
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
        mode_slots(
            M.UNIQUE,
            mask_key=marker,
            namespace=NS,
            distinct=d,
            home_slots=np.array([0, 1, 0]),
            forbidden=[np.empty(0, dtype=np.int64)] * 3,
            pool_values=np.array(["a", "a"], dtype=object),
            scale=1.0,
        )
    assert marker.decode() not in str(info.value)


# -- NO-OWN-VALUE S2 (bind, pooled routes): no row receives its own value ------------------------

NAMES = ["Ana", "Bea", "Cy"]
FOUR = ["Ana", "Bea", "Cy", "Di"]
ALL_MODES = [M.REUSE, M.UNIQUE, M.MATCH_SOURCE_CARDINALITY, M.SCALE_SOURCE_CARDINALITY]


def _key(i: int) -> bytes:
    return bytes([i]) + KEY[1:]


def _first_pick(key: bytes, value: str, size: int, ns: str = NS) -> int:
    return derive_index(key, ns, faker_key_bytes(value), pool_size=size)


def _self_pick_key(pool: list[str], value: str) -> bytes:
    """The first candidate key under which `value` draws its own slot from `pool` (a pinned key)."""
    for i in range(256):
        if pool[_first_pick(_key(i), value, len(pool))] == value:
            return _key(i)
    raise AssertionError("no candidate key draws the value itself")


def _own(source: list, out: pd.Series) -> np.ndarray:
    kept = pd.Series(source, dtype=object)
    return own_value_rows(kept, pd.Series(out.tolist(), dtype=object))


@pytest.mark.parametrize("mode", ALL_MODES)
def test_no_row_receives_its_own_value_under_200_keys(mode):
    delivered = 0
    for i in range(200):
        key = bytes([i % 256, i // 256]) + KEY[2:]
        try:
            out = _sample(FOUR, FOUR, mode, scale=1.0, key=key)
        except GenerationError as exc:
            # A scale mode keeps its fixed homes, so a key whose homes collide refuses.
            assert mode is M.SCALE_SOURCE_CARDINALITY and exc.code == "uniqueness_impossible"
            continue
        delivered += 1
        assert not _own(FOUR, out).any()
    assert delivered >= 1


def test_a_reuse_self_pick_is_redrawn_in_the_suffixed_namespace_over_the_allowed_slots():
    key = _self_pick_key(NAMES, "Bea")
    out = _sample(NAMES, ["Bea", "Bea"], M.REUSE, key=key)
    allowed = [slot for slot, name in enumerate(NAMES) if name != "Bea"]
    rank = _first_pick(key, "Bea", len(allowed), NS + OWN_SUFFIX)
    assert out.tolist() == [NAMES[allowed[rank]]] * 2


def test_a_row_whose_first_pick_is_allowed_keeps_its_first_pick():
    key = next(
        _key(i)
        for i in range(256)
        if NAMES[_first_pick(_key(i), "Bea", 3)] == "Bea"
        and NAMES[_first_pick(_key(i), "Ana", 3)] != "Ana"
    )
    out = _sample(NAMES, ["Ana", "Bea"], M.REUSE, key=key)
    assert out.iloc[0] == NAMES[_first_pick(key, "Ana", 3)]


@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY])
@pytest.mark.parametrize("sources", [["Ana", "Bea"], NAMES], ids=["k<n", "k=n"])
def test_one_to_one_modes_give_no_source_its_own_value_and_keep_duplicates_together(mode, sources):
    for i in range(60):
        rows = [*sources, sources[0], None]
        out = _sample(NAMES, rows, mode, key=_key(i))
        assert not _own(rows, out).any()
        assert out.iloc[-1] is pd.NA and out.iloc[0] == out.iloc[len(sources)]
        assert len(set(out.dropna())) == len(sources)


def test_placement_receives_the_corrected_homes_and_the_forbidden_values(monkeypatch):
    key = _self_pick_key(FOUR, "Bea")
    seen: dict = {}
    real = vk.place_one_to_one

    def spy(mask_key, namespace, key_bytes, homes, ids, forbidden=None, **kw):
        seen["homes"], seen["forbidden"] = np.asarray(homes).tolist(), forbidden
        return real(mask_key, namespace, key_bytes, homes, ids, forbidden, **kw)

    monkeypatch.setattr(vk, "place_one_to_one", spy)
    _sample(FOUR, ["Ana", "Bea"], M.UNIQUE, key=key)
    own_slot = FOUR.index("Bea")
    allowed = [slot for slot in range(len(FOUR)) if slot != own_slot]
    rank = _first_pick(key, "Bea", len(allowed), NS + OWN_SUFFIX)
    assert seen["homes"][1] == allowed[rank]
    assert list(seen["forbidden"][1]) == [FOUR.index("Bea")]
    assert list(seen["forbidden"][0]) == [FOUR.index("Ana")]


def test_a_bad_placement_that_delivers_an_alias_is_refused_by_the_closing_check(monkeypatch):
    monkeypatch.setattr(
        vk, "place_one_to_one", lambda *a, **k: np.array([FOUR.index("Ana"), FOUR.index("Bea")])
    )
    with pytest.raises(GenerationError) as info:
        _sample(FOUR, ["Ana", "Bea"], M.UNIQUE)
    assert info.value.code == "own_value_comparison_unproven"
    assert "Ana" not in str(info.value)


def test_both_spellings_of_one_key_get_the_same_allowed_name():
    pool = ["José", "Ana", "Luis"]
    composed, decomposed = "Jos\u00e9", "Jose\u0301"
    assert composed != decomposed and faker_key_bytes(composed) == faker_key_bytes(decomposed)
    key = _self_pick_key(pool, composed)  # the first pick is the composed spelling itself
    for rows in ([composed, decomposed], [decomposed, composed]):
        out = _sample(pool, rows, M.UNIQUE, key=key)
        assert out.iloc[0] == out.iloc[1] and out.iloc[0] != composed


def test_one_key_with_two_own_value_spellings_is_cleared_against_both_in_any_row_order():
    utc = pd.Timestamp("2020-01-01 00:00", tz="UTC")
    paris = pd.Timestamp("2020-01-01 01:00", tz="Europe/Paris")  # the same instant
    assert utc == paris and faker_key_bytes(utc) == faker_key_bytes(paris)
    label = "2020-01-01 01:00:00+01:00"
    pool = ["x", "y", label]
    # A key whose first pick is the Paris text: allowed for the UTC cell, own for the Paris cell.
    key = next(
        _key(i)
        for i in range(256)
        if pool[derive_index(_key(i), NS, faker_key_bytes(utc), pool_size=3)] == label
    )
    for mode in (M.UNIQUE, M.MATCH_SOURCE_CARDINALITY):
        got = []
        for rows in ([utc, paris], [paris, utc]):
            out = _sample(pool, rows, mode, key=key)
            assert label not in out.tolist() and len(set(out)) == 1
            got.append(out.iloc[0])
        assert got[0] == got[1]


@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY])
def test_text_columns_with_an_embedded_nul_keep_two_keys(mode):
    a, b = "a\x00x", "a\x00y"
    pool = [f"n{i}" for i in range(20)]
    column = pd.Series([a, b], dtype="string[python]")
    out = PoolSampler().sample(
        _real_pool(pool),
        2,
        mode=mode,
        seed=KEY,
        source=column,
        namespace=NS,
        deterministic=True,
        table="t",
        column="c",
    )
    assert len(set(out)) == 2
    assert len(distinct_sources(column).key_bytes) == 2


def test_set_modes_count_sources_by_faker_key_not_by_equality():
    one, two = Decimal("1.0"), Decimal("1.00")
    assert one == two and faker_key_bytes(one) != faker_key_bytes(two)
    pool = ["a", "b", "c"]
    for mode in (M.UNIQUE, M.MATCH_SOURCE_CARDINALITY):
        got = {}
        for rows in ([one, two], [two, one]):
            out = _sample(pool, rows, mode)
            assert len(set(out)) == 2
            got[tuple(map(str, rows))] = dict(zip(map(str, rows), out, strict=True))
        a, b = got.values()
        assert a == b  # the same output per key, whatever the row order


@pytest.mark.parametrize("pool", [[10, 20, 30], [True, False, True]], ids=["integer", "boolean"])
def test_keyed_reuse_keeps_the_dtype_the_sampler_always_returned(pool):
    rows = ["u", "v", "w", "x"]
    out = _sample(pool, rows, M.REUSE)
    legacy = pd.Series(
        [pool[derive_index(KEY, NS, faker_key_bytes(v), pool_size=len(pool))] for v in rows]
    )
    # Disjoint sources are never redrawn, so the picks equal the legacy oracle.
    pd.testing.assert_series_equal(out, legacy, check_dtype=True)
    with_null = _sample(pool, ["u", None], M.REUSE)
    assert with_null.dtype == object and with_null.iloc[1] is pd.NA


@pytest.mark.parametrize("mode", [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY, M.SCALE_SOURCE_CARDINALITY])
def test_set_modes_return_an_object_series_as_before(mode):
    out = _sample([10, 20, 30, 40], ["u", "v"], mode)
    assert out.dtype == object


def test_a_one_value_pool_refuses_and_a_two_value_pool_that_holds_a_source_swaps_by_refusal():
    for mode in ALL_MODES:
        with pytest.raises(GenerationError) as info:
            _sample(["Ana"], ["Ana"], mode)
        assert info.value.code == "own_value_no_alternative"
    with pytest.raises(GenerationError) as info:
        _sample(["Y", "N"], ["Y"], M.REUSE)
    assert info.value.code == "own_value_forced_swap"


@pytest.mark.parametrize("mode", ALL_MODES)
def test_an_all_null_batch_delivers_null_even_over_a_one_key_pool(mode):
    out = _sample(["Ana"], [None, None], mode)
    assert out.isna().all() and len(out) == 2


SET_MODES = [M.UNIQUE, M.MATCH_SOURCE_CARDINALITY, M.SCALE_SOURCE_CARDINALITY]


def _sample_typed(pool: list, source: pd.Series, mode: M, key: bytes = KEY) -> pd.Series:
    return PoolSampler().sample(
        _real_pool(pool),
        len(source),
        mode=mode,
        seed=key,
        source=source,
        namespace=NS,
        deterministic=True,
        scale=2.0,
        table="t",
        column="c",
    )


@pytest.mark.parametrize("mode", SET_MODES)
def test_float32_source_in_a_two_value_pool_refuses_as_a_forced_swap_before_any_draw(mode):
    source = pd.Series([0.1], dtype="float32")
    with pytest.raises(GenerationError) as info:
        _sample_typed(["0.1", "safe"], source, mode)
    assert info.value.code == "own_value_forced_swap"


@pytest.mark.parametrize("mode", SET_MODES)
def test_float32_source_never_receives_its_own_text_when_an_alternative_exists(mode):
    pool = ["0.1", "safe", "other"]
    wide = float(np.float32(0.1))
    # A key whose first pick is "0.1": the draw must move off it, not trip the closing check.
    key = next(_key(i) for i in range(256) if pool[_first_pick(_key(i), wide, len(pool))] == "0.1")
    source = pd.Series([0.1, 0.1], dtype="float32")
    out = _sample_typed(pool, source, mode, key=key)
    assert "0.1" not in out.tolist() and set(out) <= {"safe", "other"}


def test_representatives_are_rows_of_the_source_and_keep_its_dtype():
    f32 = distinct_sources(pd.Series([0.1, None, 0.2, 0.1], dtype="float32"))
    assert f32.representatives.dtype == np.float32
    assert f32.representatives.tolist() == [np.float32(0.1), np.float32(0.2)]
    zoned = pd.Series(
        pd.to_datetime(["2020-01-01", None, "2020-01-02"]).tz_localize("Europe/Paris")
    )
    kept = distinct_sources(zoned).representatives
    assert kept.dtype == zoned.dtype
