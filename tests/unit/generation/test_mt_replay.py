"""The MT19937 index replay equals CPython's `random.Random.choice`, state included."""

from __future__ import annotations

import random

import pytest

from decoy_engine.generation.kinds import _mt_replay
from decoy_engine.generation.kinds._mt_replay import replay_ok, replay_randbelow

_SEEDS = (0, 1, 12345, 2**40 + 7)
_SIZES = (0, 1, 7, 4096, 4097, 10_000)
# Powers of two and the values just above them reject about half of the words.
_POOLS = (1, 2, 3, 7, 8, 9, 100_003, 2**16, 2**16 + 1, 2**31, 2**31 + 1, 2**32 - 1)


def _choice_indices(rng: random.Random, n: int, k: int) -> list[int]:
    return [rng.choice(range(n)) for _ in range(k)]


@pytest.mark.parametrize("n", _POOLS)
@pytest.mark.parametrize("size", _SIZES)
@pytest.mark.parametrize("seed", _SEEDS)
def test_replay_equals_choice_and_leaves_the_same_state(seed: int, size: int, n: int) -> None:
    want_rng, got_rng = random.Random(seed), random.Random(seed)
    want = _choice_indices(want_rng, n, size)
    got = replay_randbelow(got_rng, n, size)
    assert got.tolist() == want
    assert got_rng.getstate() == want_rng.getstate()
    assert got_rng.random() == want_rng.random()


def test_replay_keeps_gauss_next_and_mixes_with_cpython_draws() -> None:
    want, got = random.Random(5), random.Random(5)
    want.gauss(0, 1)
    got.gauss(0, 1)
    out: list[int] = []
    for size in (3, 5000, 1, 40):
        out.extend(replay_randbelow(got, 1000, size).tolist())
        got.choice(range(9))
        want_part = _choice_indices(want, 1000, size)
        want.choice(range(9))
        assert out[-size:] == want_part
    assert got.getstate() == want.getstate()


@pytest.mark.parametrize("n", [0, -1, 2**32])
def test_replay_refuses_a_pool_outside_the_range(n: int) -> None:
    rng = random.Random(1)
    before = rng.getstate()
    with pytest.raises(ValueError, match="2\\*\\*32"):
        replay_randbelow(rng, n, 5)
    assert rng.getstate() == before


def test_self_test_passes_and_is_cached() -> None:
    assert replay_ok() is True
    assert _mt_replay._replay_ok_cache is True


def test_self_test_failure_is_reported_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_mt_replay, "_replay_ok_cache", None)
    monkeypatch.setattr(_mt_replay, "_load", lambda rng: (_ for _ in ()).throw(TypeError("x")))
    assert replay_ok() is False


def test_the_override_forces_the_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_mt_replay, "_replay_ok_override", False)
    assert replay_ok() is False
