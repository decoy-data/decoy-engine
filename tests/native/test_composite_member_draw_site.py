"""`gen.composite_member_draw`: the keyed composite member draw is catalogued and reproducible.

`RowLatents.build` is the first pick and `RowLatents.latent` the one suffixed redraw taken when a
masked member would return the cell's own source value. The registered provider reproduces both
from `(seed, namespace, frame)` alone."""

from __future__ import annotations

import numpy as np
import pandas as pd

from decoy_engine.execution.native._determinism_protocol import DRAW_SITES, provider_for
from decoy_engine.generation.composite._frames import RowLatents, member_slots
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.providers_v2 import ProviderSpec

_SITE = "gen.composite_member_draw"
_SEED = bytes.fromhex("1122334455667788")
_NS = "t/composite"
_POOL = [f"v{i}" for i in range(50)]


def _spec() -> ProviderSpec:
    return ProviderSpec(locale=None, deterministic=True, namespace=_NS, seed=_SEED)


def _latents(source: pd.Series, member: pd.Series) -> RowLatents:
    return RowLatents.build(
        _spec(),
        _NS,
        source=None,
        frames=[None if pd.isna(v) else faker_key_bytes(v) for v in source],
        member_sources={"m": member},
    )


def test_site_is_catalogued_with_both_row_latents_call_sites() -> None:
    site = next(s for s in DRAW_SITES if s.draw_site_id == _SITE)
    assert site.call_site == "generation/composite/_frames.py::RowLatents.build"
    assert site.mirror_call_sites == ("generation/composite/_frames.py::RowLatents.latent",)


def test_allowed_first_pick_is_the_registered_provider_draw() -> None:
    source = pd.Series(["a", "b", None])
    member = pd.Series(["not-in-pool-1", "not-in-pool-2", None])
    latents = _latents(source, member)
    provider = provider_for(_SITE)
    for row, frame in enumerate(latents.frames):
        if frame is None:
            assert not latents.present[row]
            assert not latents.words[row].any()
            continue
        raw = provider.draw(_SEED, _NS, frame)
        assert raw == b"".join(latents.part_bytes(row, p) for p in range(4))
    slots = member_slots(latents, 0, _POOL, "m")
    assert np.array_equal(slots[:2], latents.pick(0, len(_POOL))[:2])


def test_collision_takes_the_suffixed_redraw_the_provider_reproduces() -> None:
    first = _latents(pd.Series(["a"]), pd.Series(["x"])).pick(0, len(_POOL))[0]
    member = pd.Series([_POOL[first]])
    latents = _latents(pd.Series(["a"]), member)
    slots = member_slots(latents, 0, _POOL, "m")
    assert _POOL[slots[0]] != _POOL[first]
    redraw = provider_for(_SITE).draw(_SEED, _NS + OWN_SUFFIX, faker_key_bytes("a"))
    assert redraw == latents.latent(0, OWN_SUFFIX)
