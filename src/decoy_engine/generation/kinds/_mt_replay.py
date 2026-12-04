"""Replay CPython's `random.Random.choice` index draws on numpy's MT19937.

`random.Random` is MT19937. Loading its state into `np.random.MT19937` and reading raw 32-bit
words gives the words CPython's `getrandbits` reads, so the indices `choice` would draw come out
equal, and the real generator is moved on by exactly the words consumed. The caller's
`random.Random` stays the one source of truth: one `getstate` before the draw and one `setstate`
after it, so CPython draws and replayed draws can be mixed on one stream.

`replay_ok()` proves the replay against CPython once per process. Any failure there, or any
exception before the final `setstate`, leaves the stream RNG untouched.
"""

from __future__ import annotations

import random
from typing import Any

import numpy as np

# One block never exceeds this many words, whatever the batch size.
_MAX_BLOCK = 65_536
# `n` must have a bit length of at most 32: `getrandbits(k)` is then one word shifted right.
_MAX_POOL = 2**32

# Indices drawn per replay call: scratch stays one chunk whatever the batch size.
_REPLAY_CHUNK = 4096

# Test seam: True or False forces the self-test result. None runs the real self-test.
_replay_ok_override: bool | None = None
_replay_ok_cache: bool | None = None


def _load(rng: random.Random) -> tuple[np.random.MT19937, Any]:
    _version, words, gauss_next = rng.getstate()
    bit_gen = np.random.MT19937()
    bit_gen.state = {
        "bit_generator": "MT19937",
        "state": {"key": np.array(words[:624], dtype=np.uint32), "pos": int(words[624])},
    }
    return bit_gen, gauss_next


def _store(rng: random.Random, bit_gen: np.random.MT19937, gauss_next: Any) -> None:
    state = bit_gen.state["state"]
    words = (*state["key"].tolist(), int(state["pos"]))
    rng.setstate((3, words, gauss_next))


def replay_randbelow(rng: random.Random, n: int, k: int) -> np.ndarray:
    """The `k` indices `rng.choice` over a sequence of length `n` would draw, as int64.

    `_randbelow(n)` reads `getrandbits(n.bit_length())` and draws again while the value is `n`
    or more, so rejected words are consumed. The words for one batch are read in blocks, and the
    generator is moved back to the end of the `k`th accepted word.
    """
    if k <= 0:
        return np.empty(0, dtype=np.int64)
    if not 0 < n < _MAX_POOL:
        raise ValueError("replay_randbelow needs 0 < n < 2**32")
    shift = 32 - n.bit_length()
    bit_gen, gauss_next = _load(rng)
    out = np.empty(k, dtype=np.int64)
    got = 0
    while got < k:
        need = k - got
        before = bit_gen.state
        block = min(need + need // 2 + 64, _MAX_BLOCK)
        values = (bit_gen.random_raw(block) >> np.uint64(shift)).astype(np.int64)
        accepted = np.flatnonzero(values < n)
        take = min(need, accepted.size)
        out[got : got + take] = values[accepted[:take]]
        got += take
        if got == k:
            # Only the words up to the last accepted one were read; rewind and redraw them.
            used = int(accepted[take - 1]) + 1
            if used < block:
                bit_gen.state = before
                bit_gen.random_raw(used)
    _store(rng, bit_gen, gauss_next)
    return out


def replay_choice(rng: random.Random, vals: list[Any], size: int) -> list[Any]:
    """`rng.choice(vals)` for `size` rows: indices drawn in chunks, keys gathered from the list."""
    out: list[Any] = []
    for start in range(0, size, _REPLAY_CHUNK):
        idx = replay_randbelow(rng, len(vals), min(_REPLAY_CHUNK, size - start))
        out.extend([vals[i] for i in idx.tolist()])
    return out


def _self_test() -> bool:
    for seed in (0, 1, 20_261_204):
        for n in (1, 2, 7, 100_003, 2**16 + 1, 2**20 + 1):
            for size in (0, 1, 7, 4096):
                ref = random.Random(seed)
                got = random.Random(seed)
                seq = range(n)
                want = [ref.choice(seq) for _ in range(size)]
                if replay_randbelow(got, n, size).tolist() != want:
                    return False
                if got.getstate() != ref.getstate():
                    return False
                if got.random() != ref.random():
                    return False
    return True


def replay_ok() -> bool:
    """True when the replay matches CPython on this interpreter. Decided once per process."""
    global _replay_ok_cache
    if _replay_ok_override is not None:
        return _replay_ok_override
    if _replay_ok_cache is None:
        try:
            _replay_ok_cache = _self_test()
        except (KeyError, TypeError, ValueError):  # a numpy MT19937 state it cannot load
            _replay_ok_cache = False
    return _replay_ok_cache
