"""GEO-KEEP G2: the candidate memo gives the draw's answer once per distinct source tuple, and
a framed draw split across calls equals one call over all rows."""

from __future__ import annotations

import tracemalloc
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.generation.composite import frame_members, keep_warning_counts, locality
from decoy_engine.generation.composite._address import CompositeAddress
from decoy_engine.generation.composite._city_state_zip import CompositeCityStateZip
from decoy_engine.generation.composite._locality import (
    CandidateMemo,
    Locality,
    build_locality,
    city_key,
    state_code,
)
from decoy_engine.providers_v2._adapter import ProviderSpec

SEED = (0x0123456789).to_bytes(8, "big")
STATES = ["TX", "tx", "Texas", "Tex", None, "DC", "N/A", "AE", "CA"]
CITIES = ["Houston", "Dallas", None, "Washington", "Austin"]
ZIPS = ["77001", "75201", None, "20001", "73301"]


def _tuples(n: int) -> tuple[list[Any], list[Any], list[Any]]:
    states = [STATES[i % len(STATES)] for i in range(n)]
    cities = [CITIES[(i * 3) % len(CITIES)] for i in range(n)]
    zips = [ZIPS[(i * 7) % len(ZIPS)] for i in range(n)]
    return states, cities, zips


@pytest.mark.parametrize("keep", [True, False])
def test_the_memo_returns_the_candidates_of_a_direct_call(keep: bool) -> None:
    loc = locality()
    memo = CandidateMemo(loc, keep=keep)
    states, cities, zips = _tuples(120)
    for s, c, z in zip(states, cities, zips, strict=True):
        direct = loc.row_candidates(keep=keep, state=s, city=c, zip_code=z)
        got = memo.get(s, c, z)
        assert got.size == direct.size
        assert [int(got.rows(i)) for i in range(min(got.size, 25))] == [
            int(direct.rows(i)) for i in range(min(direct.size, 25))
        ]


def test_the_memo_scans_each_distinct_tuple_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[object, object, object]] = []
    real = Locality.row_candidates

    def counted(
        self: Locality, *, keep: bool, state: object, city: object, zip_code: object
    ) -> Any:
        calls.append((state, city, zip_code))
        return real(self, keep=keep, state=state, city=city, zip_code=zip_code)

    monkeypatch.setattr(Locality, "row_candidates", counted)
    states, cities, zips = _tuples(500)
    memo = CandidateMemo(locality(), keep=True)
    for s, c, z in zip(states, cities, zips, strict=True):
        memo.get(s, c, z)
    assert len(calls) == len(set(zip(states, cities, zips, strict=True)))


def test_the_warning_counts_equal_a_per_row_recount() -> None:
    states, cities, zips = _tuples(400)
    members = {
        "city": pd.Series(cities, dtype=object),
        "state": pd.Series(states, dtype=object),
        "zip": pd.Series(zips, dtype=object),
    }
    drawn = [i % 5 != 0 for i in range(400)]
    loc = locality()
    from decoy_engine.generation.composite import state_code

    unknown = small = 0
    masked_null = [members[c].isna().to_numpy() for c in ("city", "zip")]
    for i, d in enumerate(drawn):
        if not d:
            continue
        if state_code(states[i], loc.state_aliases) is None and not all(m[i] for m in masked_null):
            unknown += 1
        small += (
            loc.row_candidates(keep=True, state=states[i], city=cities[i], zip_code=zips[i]).size
            < 20
        )
    assert keep_warning_counts(members, ("state",), drawn) == (unknown, small)


def _spec(extra: dict[str, object]) -> ProviderSpec:
    return ProviderSpec(locale="en_US", deterministic=True, namespace="n", seed=SEED, extra=extra)


@pytest.mark.parametrize("name", ["composite_city_state_zip", "composite_address"])
def test_a_framed_draw_split_across_calls_equals_one_call(name: str) -> None:
    n = 90
    states, cities, zips = _tuples(n)
    members = {
        "city": pd.Series(cities, dtype=object),
        "state": pd.Series(states, dtype=object),
        "zip": pd.Series(zips, dtype=object),
    }
    streets = [f"{i} Main Street" if i % 4 else None for i in range(n)]
    if name == "composite_address":
        members["street_address"] = pd.Series(streets, dtype=object)
        gen: Any = CompositeAddress(coherent_namespace="n", pool_size=300)
    else:
        gen = CompositeCityStateZip(coherent_namespace="n")
    spec = _spec({"keep": ["state"]})
    order = sorted(members)
    frames = frame_members([members[c] for c in order])

    def call(lo: int, hi: int) -> dict[str, pd.Series]:
        part = {c: s.iloc[lo:hi].reset_index(drop=True) for c, s in members.items()}
        return gen.generate_bundle(
            spec, hi - lo, deterministic=True, frames=frames[lo:hi], member_sources=part
        )

    whole = call(0, n)
    cut = 37
    first, second = call(0, cut), call(cut, n)
    for column, series in whole.items():
        joined = pd.concat([first[column], second[column]], ignore_index=True)
        assert joined.tolist() == series.tolist(), column


def test_a_binary_city_is_blocked_like_its_text() -> None:
    loc = locality()
    text = loc.row_candidates(keep=False, state="ZZ", city="Washington", zip_code=None)
    binary = loc.row_candidates(keep=False, state="ZZ", city=b"Washington", zip_code=None)
    assert text.blocked.slots().size > 0
    assert (binary.scope, binary.blocked.slots().tolist()) == (
        text.scope,
        text.blocked.slots().tolist(),
    )
    for form in (bytearray(b"Washington"), memoryview(b"Washington")):
        got = loc.row_candidates(keep=False, state="ZZ", city=form, zip_code=None)
        assert got.blocked.slots().tolist() == text.blocked.slots().tolist()


def test_a_binary_state_and_zip_read_as_their_text() -> None:
    loc = locality()
    text = loc.row_candidates(keep=False, state="TX", city=None, zip_code="77001")
    binary = loc.row_candidates(keep=False, state=b"TX", city=None, zip_code=b"77001")
    assert binary.blocked.slots().tolist() == text.blocked.slots().tolist()


def test_undecodable_bytes_block_nothing() -> None:
    loc = locality()
    got = loc.row_candidates(keep=False, state=None, city=b"\xff\xfe", zip_code=None)
    assert got.blocked.slots().size == 0


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_an_int_and_a_float16_zip_never_share_a_memo_entry(order: tuple[int, int]) -> None:
    """Python holds `10000 == np.float16(10000)` as one dict key, but float16 reads "10001" as
    its own ZIP and an int does not. Each answers as a direct call would, in either order."""
    loc = locality()
    cells = [10000, np.float16(10000)]
    memo = CandidateMemo(loc, keep=False)
    for i in order:
        got = memo.get(None, None, cells[i])
        direct = loc.row_candidates(keep=False, state=None, city=None, zip_code=cells[i])
        assert got.blocked.slots().tolist() == direct.blocked.slots().tolist()
    ints = loc.row_candidates(keep=False, state=None, city=None, zip_code=10000).blocked.slots()
    halves = loc.row_candidates(
        keep=False, state=None, city=None, zip_code=cells[1]
    ).blocked.slots()
    assert ints.tolist() != halves.tolist()


def test_a_cell_with_no_safe_key_bypasses_the_memo(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = Locality.row_candidates

    def counted(self: Locality, **kw: Any) -> Any:
        calls.append(1)
        return real(self, **kw)

    monkeypatch.setattr(Locality, "row_candidates", counted)
    memo = CandidateMemo(locality(), keep=False)
    unhashable = ["77001"]
    memo.get(None, None, unhashable)
    memo.get(None, None, unhashable)
    assert len(calls) == 2


@pytest.mark.parametrize("name", ["composite_city_state_zip", "composite_address"])
def test_a_float16_zip_reaches_the_exclusion_as_a_float16(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`Series.tolist` widens a float16 to a float, and the zip rule judges the two differently
    ("10001" is a float16 10000's own ZIP). The draw hands the memo the stored scalar."""
    seen: list[type] = []
    real = CandidateMemo.get

    def spy(self: CandidateMemo, state: object, city: object, zip_code: object) -> Any:
        seen.append(type(zip_code))
        return real(self, state, city, zip_code)

    monkeypatch.setattr(CandidateMemo, "get", spy)
    n = 4
    members = {
        "city": pd.Series([None] * n, dtype=object),
        "state": pd.Series([None] * n, dtype=object),
        "zip": pd.Series([10000] * n, dtype="float16"),
    }
    if name == "composite_address":
        members["street_address"] = pd.Series(["1 Main Street"] * n, dtype=object)
        gen: Any = CompositeAddress(coherent_namespace="n", pool_size=300)
    else:
        gen = CompositeCityStateZip(coherent_namespace="n")
    frames = frame_members([members[c] for c in sorted(members)])
    gen.generate_bundle(_spec({}), n, deterministic=True, frames=frames, member_sources=members)
    assert seen
    assert set(seen) == {np.float16}


@pytest.mark.parametrize(
    ("name", "masked"),
    [
        ("composite_city_state_zip", {"city", "zip"}),
        ("composite_address", {"street_address", "city", "zip"}),
    ],
)
def test_the_generator_returns_no_key_for_the_kept_state(name: str, masked: set[str]) -> None:
    """The Arrow assembler restores the source array of an untouched column, so a `state` key
    here would never show in delivery. This pins the generator's own contract."""
    n = 6
    members = {
        "city": pd.Series(["Houston"] * n, dtype=object),
        "state": pd.Series(["TX"] * n, dtype=object),
        "zip": pd.Series(["77001"] * n, dtype=object),
    }
    if name == "composite_address":
        members["street_address"] = pd.Series(["1 Main Street"] * n, dtype=object)
        gen: Any = CompositeAddress(coherent_namespace="n", pool_size=300)
    else:
        gen = CompositeCityStateZip(coherent_namespace="n")
    frames = frame_members([members[c] for c in sorted(members)])
    out = gen.generate_bundle(
        _spec({"keep": ["state"]}), n, deterministic=True, frames=frames, member_sources=members
    )
    assert set(out) == masked


@pytest.mark.parametrize("name", ["composite_city_state_zip", "composite_address"])
@pytest.mark.parametrize("cell", [["77001", "77002"], np.array([77001, 77002])])
def test_a_multi_element_zip_cell_is_a_container_not_a_scalar(name: str, cell: Any) -> None:
    """`pd.isna` of a two-element cell is two booleans and raises in a branch; the engine's own
    null predicate treats it as a value that excludes nothing."""
    n = 3
    members = {
        "city": pd.Series([None] * n, dtype=object),
        "state": pd.Series([None] * n, dtype=object),
        "zip": pd.Series([cell] * n, dtype=object),
    }
    if name == "composite_address":
        members["street_address"] = pd.Series(["1 Main Street"] * n, dtype=object)
        gen: Any = CompositeAddress(coherent_namespace="n", pool_size=300)
    else:
        gen = CompositeCityStateZip(coherent_namespace="n")
    frames = frame_members([members[c] for c in sorted(members)])
    out = gen.generate_bundle(
        _spec({}), n, deterministic=True, frames=frames, member_sources=members
    )
    assert all(len(series) == n for series in out.values())


@pytest.mark.parametrize("street", [["1 Main Street", "2 Oak Road"], np.array(["a", "b"])])
def test_a_multi_element_street_cell_is_a_container_not_a_scalar(street: Any) -> None:
    n = 3
    members = {
        "city": pd.Series([None] * n, dtype=object),
        "state": pd.Series([None] * n, dtype=object),
        "zip": pd.Series(["77001"] * n, dtype=object),
        "street_address": pd.Series([street] * n, dtype=object),
    }
    gen = CompositeAddress(coherent_namespace="n", pool_size=300)
    frames = frame_members([members[c] for c in sorted(members)])
    out = gen.generate_bundle(
        _spec({}), n, deterministic=True, frames=frames, member_sources=members
    )
    assert all(len(series) == n for series in out.values())


def test_a_remembered_address_does_not_hold_the_rows_of_its_state() -> None:
    """A full mask blocks the whole source state (thousands of rows in Texas). One table can hold
    hundreds of thousands of different addresses, so each may cost only a few small arrays."""
    loc = locality()
    n = 500
    zips = [f"78701-{i:04d}" for i in range(n)]
    loc.row_candidates(keep=False, state="TX", city="Austin", zip_code=zips[0])  # warm the tables
    memo = CandidateMemo(loc, keep=False)
    tracemalloc.start()
    try:
        for z in zips:
            memo.get("TX", "Austin", z)
        held, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert held / n < 2_000


def test_a_full_memo_starts_over_and_gives_the_same_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(CandidateMemo, "MAX_ENTRIES", 4)
    loc = locality()
    memo = CandidateMemo(loc, keep=False)
    for s, c, z in zip(*_tuples(120), strict=True):
        got, direct = (
            memo.get(s, c, z),
            loc.row_candidates(keep=False, state=s, city=c, zip_code=z),
        )
        assert len(memo._seen) <= 4
        assert got.size == direct.size
        picks = np.arange(got.size)
        assert np.array_equal(got.rows(picks), direct.rows(picks))


@pytest.mark.parametrize("keep", [True, False])
def test_the_allowed_rows_are_the_scope_less_the_state_city_and_zip(keep: bool) -> None:
    """The candidates against a plain set difference, so the run form cannot move a draw."""
    loc = locality()
    for s, c, z in sorted(set(zip(*_tuples(45), strict=True)), key=repr):
        scope = loc.scope(s) if keep else loc.scope()
        code = state_code(s, loc.state_aliases)
        want = [
            i
            for i in range(scope.start, scope.stop)
            if not (
                (not keep and code is not None and loc.triples[i][1] == code)
                or (c is not None and city_key(loc.triples[i][0]) == city_key(c))
                or (z is not None and loc.triples[i][2] == z)
            )
        ]
        got = loc.row_candidates(keep=keep, state=s, city=c, zip_code=z)
        assert got.size == len(want)
        assert got.rows(np.arange(got.size)).tolist() == want


# Rows 3 to 6 are the source state. Its city and its zip also sit just outside both edges.
_EDGES = [
    ("Far", "AA", "10000"),
    ("Mid", "AA", "10001"),
    ("Edge", "AA", "20000"),
    ("Edge", "BB", "20001"),
    ("In", "BB", "20002"),
    ("In", "BB", "20003"),
    ("Edge", "BB", "30000"),
    ("Out", "CC", "30000"),
    ("Edge", "CC", "40000"),
    ("Last", "CC", "40001"),
]


@pytest.mark.parametrize(("keep", "want"), [(False, [0, 1, 9]), (True, [4, 5])])
def test_rows_that_touch_the_edges_of_the_state_are_blocked_once(
    keep: bool, want: list[int]
) -> None:
    loc = build_locality(_EDGES, {"aa": "AA", "bb": "BB", "cc": "CC"})
    got = loc.row_candidates(keep=keep, state="BB", city="Edge", zip_code="30000")
    assert got.size == len(want)
    assert got.rows(np.arange(got.size)).tolist() == want
