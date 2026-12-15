"""KEY-ONE E3 review: an orphan FK value keys like the parent row that later holds it.

The law: for a declared REMAP key pair (`REMAP_KEY_PAIRS`), when the join calls a child value `c`
and a parent value `p` equal (`fk_join_key(p) == fk_join_key(c)`), the raw child value has the same
faker key bytes as the parent value, so a parent row appearing never changes the fake. The pairs
the table does not admit are refused before a row is read (test_remap_key_pairs.py).
"""

from __future__ import annotations

import itertools
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.internal.fk_tokens import fk_join_key
from decoy_engine.internal.key_domain import (
    REMAP_KEY_PAIRS,
    KeyDomain,
    column_key_domain,
    key_domain,
)

POOL: list[Any] = [
    True,
    False,
    0,
    1,
    2,
    -1,
    2**53,
    2**54,
    2**63,
    1.0,
    0.0,
    -0.0,
    2.0,
    float(2**53),
    float(2**54),
    float(2**63),
    1e300,
    1.5,
    -2.25,
    float("inf"),
    "a",
    "1",
    datetime(2024, 1, 2, 3, 4, 5),
    pd.Timestamp("2024-01-02 03:04:05").as_unit("s"),
    pd.Timestamp("2024-01-02 03:04:05").as_unit("ns"),
    pd.Timestamp("2024-01-02 03:04:05.000000007"),
]


def _check(parent: Any, child: Any) -> None:
    if (key_domain(parent), key_domain(child)) not in REMAP_KEY_PAIRS:
        return
    if fk_join_key(parent) != fk_join_key(child):
        return
    assert faker_key_bytes(child) == faker_key_bytes(parent), (parent, child)


@pytest.mark.parametrize(("parent", "child"), list(itertools.product(POOL, POOL)))
def test_orphan_keys_like_its_parent_row(parent: Any, child: Any) -> None:
    _check(parent, child)


@settings(max_examples=300, deadline=None)
@given(st.sampled_from(POOL), st.sampled_from([*POOL, 3, 4.0, 2**60, float(2**60)]))
def test_law_over_sampled_values(parent: Any, child: Any) -> None:
    _check(parent, child)


def test_column_domain_of_columns() -> None:
    assert column_key_domain(pd.Series([True, False])) is KeyDomain.BOOL
    assert column_key_domain(pd.Series([1, 2])) is KeyDomain.INT
    assert column_key_domain(pd.Series([1.5])) is KeyDomain.FLOAT
    assert column_key_domain(pd.Series(["a"])) is KeyDomain.TEXT
    assert column_key_domain(pd.Series(["a", 1])) is None
    assert column_key_domain(pd.Series([True, 2])) is None
    assert column_key_domain(pd.Series(pd.to_datetime(["2024-01-01"]))) is KeyDomain.TS_NAIVE
    assert (
        column_key_domain(pd.Series(pd.to_datetime(["2024-01-01"], utc=True))) is KeyDomain.TS_AWARE
    )
    assert column_key_domain(pd.Series([date(2024, 1, 1)], dtype=object)) is KeyDomain.EXACT
    assert column_key_domain(pd.Series([Decimal("1.5")], dtype=object)) is KeyDomain.EXACT


def test_a_datetime_object_column_is_naive_aware_or_mixed() -> None:
    naive = datetime(2024, 1, 1)
    aware = datetime(2024, 1, 1, tzinfo=timezone.utc)
    assert column_key_domain(pd.Series([naive, naive], dtype=object)) is KeyDomain.TS_NAIVE
    assert column_key_domain(pd.Series([aware, aware], dtype=object)) is KeyDomain.TS_AWARE
    assert column_key_domain(pd.Series([aware, naive], dtype=object)) is None
    assert column_key_domain(pd.Series([naive, aware], dtype=object)) is None
