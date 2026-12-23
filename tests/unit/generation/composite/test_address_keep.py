"""GEO-KEEP G2: the keyed address draw with member sources.

A source street that is in the pool is never delivered again, a kept state is never returned, and
the locality leaves out the source city and zip.
"""

from __future__ import annotations

import pandas as pd

from decoy_engine.generation.composite._address import CompositeAddress
from decoy_engine.generation.composite._locality import locality
from decoy_engine.providers_v2._adapter import ProviderSpec

NS = "a"
SEED = (0x0123456789).to_bytes(8, "big")


def _spec(extra: dict[str, object]) -> ProviderSpec:
    return ProviderSpec(locale="en_US", deterministic=True, namespace=NS, seed=SEED, extra=extra)


def test_a_source_street_in_the_pool_is_never_delivered_again() -> None:
    gen = CompositeAddress(coherent_namespace=NS, pool_size=4)
    spec = _spec({"keep": ["state"]})
    pool = [str(s) for s in gen._street_pool(spec)]
    n = 300
    streets = [pool[i % len(pool)] for i in range(n)]
    sources = {
        "street_address": pd.Series(streets, dtype=object),
        "city": pd.Series(["Houston"] * n, dtype=object),
        "state": pd.Series(["TX"] * n, dtype=object),
        "zip": pd.Series(["77001"] * n, dtype=object),
    }
    frames = [f"row-{i}".encode() for i in range(n)]
    out = gen.generate_bundle(spec, n, deterministic=True, frames=frames, member_sources=sources)
    assert "state" not in out
    assert all(a != b for a, b in zip(out["street_address"], streets, strict=True))
    assert all(
        c != "Houston" and z != "77001" for c, z in zip(out["city"], out["zip"], strict=True)
    )
    assert all(
        (c, "TX", z) in locality().triple_set for c, z in zip(out["city"], out["zip"], strict=True)
    )


def test_a_full_mask_returns_the_state_but_never_the_source_state() -> None:
    gen = CompositeAddress(coherent_namespace=NS, pool_size=50)
    n = 200
    sources = {
        "street_address": pd.Series([None] * n, dtype=object),
        "city": pd.Series(["Houston"] * n, dtype=object),
        "state": pd.Series(["TX"] * n, dtype=object),
        "zip": pd.Series(["77001"] * n, dtype=object),
    }
    frames = [f"row-{i}".encode() for i in range(n)]
    out = gen.generate_bundle(
        _spec({}), n, deterministic=True, frames=frames, member_sources=sources
    )
    assert set(out) == {"street_address", "city", "state", "zip"}
    assert "TX" not in set(out["state"])
