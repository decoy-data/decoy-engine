"""NO-OWN-VALUE S3a-core: the shared member-slot helper of the composite generators.

`RowLatents` holds one derive per framed row; `member_slots` turns it into a pool slot that is never
the row's own source value. Oracles use `determinism.derive` and plain list scans only.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.determinism import derive
from decoy_engine.generation.composite import CompositeError
from decoy_engine.generation.composite import _frames as frames_module
from decoy_engine.generation.composite._frames import RowLatents, member_slots
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.providers_v2._adapter import ProviderSpec

SEED = bytes(range(32))
NS = "ns/members"
POOL = [f"Name{i:05d}" for i in range(5000)]


def _spec() -> ProviderSpec:
    return ProviderSpec(locale=None, deterministic=True, namespace=NS, seed=SEED, extra={})


def _frames(count: int) -> list[bytes | None]:
    return [f"row-{i}".encode() for i in range(count)]


def _build(frames: list[bytes | None], sources: dict[str, pd.Series] | None) -> RowLatents:
    return RowLatents.build(_spec(), NS, source=None, frames=frames, member_sources=sources)


def _word(frame: bytes, part: int, namespace: str = NS) -> int:
    return int.from_bytes(derive(SEED, namespace, frame)[8 * part : 8 * part + 8], "big")


def _count_derives(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    real = frames_module.derive

    def counting(seed: bytes, namespace: str, frame: bytes) -> bytes:
        calls.append(namespace)
        return real(seed, namespace, frame)

    monkeypatch.setattr(frames_module, "derive", counting)
    return calls


def test_pick_equals_the_big_endian_word_modulo_size() -> None:
    """U6: every part, sizes from 2 to 2**56, and a null frame is not present."""
    frames: list[bytes | None] = [*_frames(1000), None]
    latents = _build(frames, None)
    assert latents.present.tolist() == [True] * 1000 + [False]
    for part in range(4):
        for size in (2, 3, 7, 10_000, 2**32 + 7, 2**56):
            got = latents.pick(part, size)
            want = [_word(f, part) % size for f in frames[:1000]]
            assert got[:1000].tolist() == want
            assert latents.pick_at(17, part, size) == want[17]
        assert latents.part_bytes(5, part) == derive(SEED, NS, frames[5])[8 * part : 8 * part + 8]


def test_generation_path_returns_first_picks_and_draws_nothing_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """U7: the `source=` path (no frames) is not masking: no member source, no own-value derive."""
    source = pd.Series([f"v{i}" for i in range(50)], dtype=object)
    latents = RowLatents.build(_spec(), NS, source=source, frames=None, member_sources=None)
    assert latents.masking is False
    calls = _count_derives(monkeypatch)
    slots = member_slots(latents, 1, POOL, "last_name")
    assert calls == []
    assert slots.tolist() == latents.pick(1, len(POOL)).tolist()


def test_only_present_non_null_cells_are_keyed(monkeypatch: pytest.MonkeyPatch) -> None:
    """U8: `at` is the non-null rows of `null_mask`, for every spelling of a null."""
    frames: list[bytes | None] = _frames(8)
    frames[6] = None
    cells = pd.Series(
        ["a", None, float("nan"), pd.NA, pd.NaT, np.float64("nan"), "g", "h"], dtype=object
    )
    seen: list[list[object]] = []
    real = frames_module.keyed_slots

    def spy(source: Any, values: Any, **kwargs: Any) -> Any:
        seen.append(list(source.tolist()))
        return real(source, values, **kwargs)

    monkeypatch.setattr(frames_module, "keyed_slots", spy)
    latents = _build(frames, {"first_name": cells})
    slots = member_slots(latents, 0, POOL, "first_name")
    assert seen == [["a", "h"]]
    assert slots.tolist()[1:6] == latents.pick(0, len(POOL)).tolist()[1:6]
    assert slots[6] == 0


def test_an_all_null_source_makes_no_keyed_call(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("keyed_slots must not run for an all-null source")

    monkeypatch.setattr(frames_module, "keyed_slots", refuse)
    cells = pd.Series([None, pd.NA, float("nan")], dtype=object)
    latents = _build(_frames(3), {"first_name": cells})
    assert (
        member_slots(latents, 0, POOL, "first_name").tolist() == latents.pick(0, len(POOL)).tolist()
    )


def test_a_missing_member_source_is_refused_with_its_code() -> None:
    """U9: masking with the column absent fails closed, value-free."""
    latents = _build(_frames(2), {"other": pd.Series(["x", "y"], dtype=object)})
    with pytest.raises(CompositeError) as exc:
        member_slots(latents, 0, POOL, "first_name")
    assert exc.value.code == "deterministic_requires_source_and_seed"
    no_map = _build(_frames(2), None)
    with pytest.raises(CompositeError):
        no_map.member_source("first_name")


def _redrawn(row: int, part: int, own: int) -> int:
    """The oracle: the OWN_SUFFIX word modulo the two allowed slots, in pool order."""
    allowed = [s for s in range(3) if s != own]
    return allowed[_word(f"row-{row}".encode(), part, NS + OWN_SUFFIX) % 2]


def test_the_redraw_cache_holds_only_redrawn_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """U10: a self-picked row is redrawn once under OWN_SUFFIX; a second member reuses the derive.

    A source that holds its own first pick is redrawn over the other two slots, in pool order."""
    pool = ["only-a", "only-b", "only-c"]
    frames = _frames(40)
    probe = _build(frames, None)
    own_rows = [i for i in range(40) if i % 4 == 0]
    first0 = probe.pick(0, 3)
    first1 = probe.pick(1, 3)
    cells0 = pd.Series(
        [pool[first0[i]] if i in own_rows else "elsewhere" for i in range(40)], dtype=object
    )
    cells1 = pd.Series(
        [pool[first1[i]] if i in own_rows else "elsewhere" for i in range(40)], dtype=object
    )
    latents = _build(frames, {"a": cells0, "b": cells1})
    calls = _count_derives(monkeypatch)
    slots0 = member_slots(latents, 0, pool, "a")
    assert calls == [NS + OWN_SUFFIX] * 10
    assert sorted(r for r, _ in latents.redraws) == own_rows
    assert all(slots0[i] == _redrawn(i, 0, first0[i]) for i in own_rows)
    assert all(slots0[i] == first0[i] for i in range(40) if i not in own_rows)
    slots1 = member_slots(latents, 1, pool, "b")
    assert len(calls) == 10
    assert len(latents.redraws) == 10
    assert all(slots1[i] == _redrawn(i, 1, first1[i]) for i in own_rows)
