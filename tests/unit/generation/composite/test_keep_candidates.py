"""GEO-KEEP G2: the candidate memo gives the draw's answer once per distinct source tuple, and
a framed draw split across calls equals one call over all rows."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from decoy_engine.generation.composite import frame_members, keep_warning_counts, locality
from decoy_engine.generation.composite._address import CompositeAddress
from decoy_engine.generation.composite._city_state_zip import CompositeCityStateZip
from decoy_engine.generation.composite._locality import CandidateMemo, Locality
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
