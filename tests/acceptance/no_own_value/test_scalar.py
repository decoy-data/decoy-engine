"""NO-OWN-VALUE S2-bind-computed: the scalar `reuse` pick of a pooled provider, and AT-D3.

AT-N1, N4, N5 and N6 run the public sampler over real pools. AT-D3 runs the handler's exact
integer view and a general `replace` of a prepared pool.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.execution._strategies import _faker
from decoy_engine.generation.pool import CardinalityMode, PoolSampler, own_value_ready
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    COLUMN,
    NS,
    TABLE,
    first_key,
    own_cells,
    real_pool,
    run_handler,
    scalar_first,
    scalar_pick,
)

STATES = ["Texas", "Ohio", "Maine", "Utah", "Iowa", "Idaho"]


def _sample(pool: Any, source: pd.Series, key: bytes) -> pd.Series:
    return PoolSampler().sample(
        pool,
        len(source),
        mode=CardinalityMode.REUSE,
        seed=key,
        source=source,
        namespace=NS,
        deterministic=True,
        scale=1.0,
        table=TABLE,
        column=COLUMN,
    )


def test_at_n1_one_state_over_two_hundred_keys_never_keeps_itself() -> None:
    pool = real_pool(STATES)
    source = pd.Series(["Texas"] * 2000)
    for key in CANDIDATE_KEYS:
        assert own_cells(source, _sample(pool, source, key)) == 0


def test_at_n1_the_handler_with_a_pinned_key_keeps_no_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key = first_key(lambda k: STATES[scalar_first(k, NS, "Texas", len(STATES))] == "Texas")
    source = pd.Series(["Texas"] * 50 + ["Ohio"] * 50)
    _, out = _run_with_pool(monkeypatch, real_pool(STATES), source, "address_state", key)
    assert own_cells(source, out) == 0


def test_at_n4_a_repeated_pool_value_is_still_never_delivered() -> None:
    values = ["a", "a", "b", "c", "b"]
    pool = real_pool(values)
    source = pd.Series(["a", "b", "c", "a", "b", "c"])
    for key in CANDIDATE_KEYS[:80]:
        assert own_cells(source, _sample(pool, source, key)) == 0


def test_at_n5_the_redraw_follows_the_scalar_oracle() -> None:
    values = ["a", "b", "c", "d", "e"]
    key = first_key(
        lambda k: (
            values[scalar_first(k, NS, "c", 5)] == "c"
            and scalar_first(k, NS, "c", 4) != scalar_first(k, NS + OWN_SUFFIX, "c", 4)
        )
    )
    pool = real_pool(values)
    source = pd.Series(["c", "zz", "a"])
    got = _sample(pool, source, key).tolist()
    assert got[0] == scalar_pick(values, "c", key, NS)
    assert got[1] == values[scalar_first(key, NS, "zz", 5)]
    assert got[2] == scalar_pick(values, "a", key, NS)


def test_at_n6_one_value_gets_one_output_whatever_the_rows_around_it() -> None:
    values = ["a", "b", "c", "d", "e", "f"]
    pool = real_pool(values)
    key = CANDIDATE_KEYS[9]
    source = pd.Series(values * 2)
    base = _sample(pool, source, key)
    assert pd.Series(values).map(dict(zip(source, base, strict=True))).tolist() == [
        scalar_pick(values, v, key, NS) for v in values
    ]
    order = np.random.default_rng(3).permutation(len(source))
    shuffled = _sample(pool, source.iloc[order].reset_index(drop=True), key)
    assert shuffled.tolist() == base.iloc[order].tolist()
    assert _sample(pool, source, CANDIDATE_KEYS[10]).tolist() != base.tolist()


# -- AT-D3: the exact integer view keeps the prepared index ---------------------------------------

BIG = 2**53 + 1
INTS = [BIG, BIG + 2, BIG + 4, 7]


class _Capture:
    """Records every pool the handler hands the sampler, then delegates."""

    def __init__(self) -> None:
        self.pools: list[Any] = []
        self._real = PoolSampler.sample

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        capture, real = self, self._real

        def sample(sampler: PoolSampler, pool: Any, *args: Any, **kw: Any) -> Any:
            capture.pools.append(pool)
            return real(sampler, pool, *args, **kw)

        monkeypatch.setattr(PoolSampler, "sample", sample)


def _run_with_pool(
    monkeypatch: pytest.MonkeyPatch, built: Any, source: pd.Series, provider: str, key: bytes
) -> tuple[_Capture, pd.Series]:
    capture = _Capture()
    capture.install(monkeypatch)
    monkeypatch.setattr(_faker.PoolBuilder, "build", lambda *_a, **_k: built)
    return capture, run_handler(source, provider, None, key, PoolCache())


def test_at_d3_the_exact_int_view_shares_the_prepared_set(monkeypatch: pytest.MonkeyPatch) -> None:
    built = real_pool(INTS)
    source = pd.Series([BIG, None, 7, BIG + 2], dtype="Int64")
    capture, out = _run_with_pool(monkeypatch, built, source, "address_zip", CANDIDATE_KEYS[0])
    assert built.own_value_set is not None
    assert capture.pools and all(p is not built for p in capture.pools)
    for view in capture.pools:
        assert view.own_value_set is built.own_value_set
        assert view.values.tolist() == INTS
    delivered = out.tolist()
    assert pd.isna(delivered[1])
    assert all(int(v) in INTS for v in delivered if not pd.isna(v))
    assert all(
        int(v) != int(s) for v, s in zip(delivered, source.tolist(), strict=True) if not pd.isna(v)
    )
    # A second call over the same cached pool reads the same original set.
    held = built.own_value_set
    capture2, _ = _run_with_pool(monkeypatch, built, source, "address_zip", CANDIDATE_KEYS[0])
    assert all(p.own_value_set is held for p in capture2.pools)


def test_at_d3_a_general_replace_starts_unprepared_and_draws_from_its_own_values() -> None:
    values = ["a", "b", "c", "d"]
    original = real_pool(values)
    own_value_ready(original)
    prepared = original.own_value_set
    permuted = ["b", "a", "d", "c"]
    # A key whose first slot is allowed in the original and is the source itself in the copy.
    key = first_key(
        lambda k: (
            values[scalar_first(k, NS, "a", 4)] != "a"
            and permuted[scalar_first(k, NS, "a", 4)] == "a"
        )
    )
    replacement = dataclasses.replace(original, values=np.array(permuted, dtype=object), arrow=None)
    assert replacement.own_value_set is None
    got = _sample(replacement, pd.Series(["a"]), key).tolist()
    assert got == [scalar_pick(permuted, "a", key, NS)] and got != ["a"]
    assert original.own_value_set is prepared
