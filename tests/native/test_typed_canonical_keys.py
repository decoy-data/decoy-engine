"""DATE-SHIFT-TYPED T1: the typed key. `canonicalize_date_days` must give the bytes the oracle's
`_canonicalize_source(date)` gives, for every day of years 1 to 9999."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pyarrow as pa
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.pool import canonicalize_date_days
from decoy_engine.generation.pool._canonicalize import _canonicalize_source

_EPOCH = dt.date(1970, 1, 1)
FIRST_DAY, LAST_DAY = -719_162, 2_932_896


def _keys(days: list[int]) -> list[bytes]:
    out = canonicalize_date_days(np.array(days, dtype=np.int64))
    assert out.type == pa.string() or out.type == pa.large_string()
    return [s.encode("utf-8") for s in out.to_pylist()]


def _oracle_key(day: int) -> bytes:
    return _canonicalize_source(_EPOCH + dt.timedelta(days=day))


@settings(max_examples=300, deadline=None)
@given(st.lists(st.integers(FIRST_DAY, LAST_DAY), min_size=1, max_size=40))
def test_keys_equal_the_oracle_bytes(days: list[int]) -> None:
    """Kills: keying on the raw day number."""
    assert _keys(days) == [_oracle_key(d) for d in days]


def test_keys_at_the_edges() -> None:
    explicit = [FIRST_DAY, 0, LAST_DAY, (dt.date(999, 12, 31) - _EPOCH).days]
    explicit.append(explicit[-1] + 1)  # 1000-01-01
    assert _keys(explicit) == [_oracle_key(d) for d in explicit]
    assert _keys([FIRST_DAY])[0] == b"0001-01-01"
    assert _keys([explicit[-2], explicit[-1]]) == [b"0999-12-31", b"1000-01-01"]
