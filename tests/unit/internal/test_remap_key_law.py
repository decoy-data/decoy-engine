"""KEY-ONE E3 review: an orphan FK value keys like the parent row that later holds it.

The law: when the join calls a child value `c` and a parent value `p` equal
(`fk_join_key(p) == fk_join_key(c)`), minting the orphan in the parent column's domain gives the
same faker key bytes as the parent value, so a parent row appearing never changes the fake.
"""

from __future__ import annotations

import itertools
from datetime import datetime
from typing import Any

import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.internal.fk_tokens import fk_join_key, fk_remap_source
from decoy_engine.internal.key_domain import KeyDomain, column_key_domain, key_domain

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

# Named exclusion: a Decimal key is its text with the scale ("1.50"), and the join folds the scale
# and an integer Decimal onto an int, so a Decimal parent can still re-key an orphan. That exists
# on main for every strategy and needs the parent's Arrow scale in `KeyDomain` (own row).
EXCLUDED_DOMAINS = ("decimal",)


def _check(parent: Any, child: Any) -> None:
    if fk_join_key(parent) != fk_join_key(child):
        return
    minted = fk_remap_source(child, key_domain(parent))
    assert faker_key_bytes(minted) == faker_key_bytes(parent), (parent, child)


@pytest.mark.parametrize(("parent", "child"), list(itertools.product(POOL, POOL)))
def test_orphan_keys_like_its_parent_row(parent: Any, child: Any) -> None:
    _check(parent, child)


@settings(max_examples=300, deadline=None)
@given(st.sampled_from(POOL), st.sampled_from([*POOL, 3, 4.0, 2**60, float(2**60)]))
def test_law_over_sampled_values(parent: Any, child: Any) -> None:
    _check(parent, child)


@pytest.mark.parametrize(
    ("parent", "child", "expected"),
    [
        (KeyDomain.BOOL, 1, True),
        (KeyDomain.BOOL, 0, False),
        (KeyDomain.BOOL, True, True),
        (KeyDomain.INT, True, 1),
        (KeyDomain.INT, False, 0),
        (KeyDomain.FLOAT, 2.0**54, 2**54),
        (None, True, True),
        (None, 5, 5),
    ],
)
def test_remap_source_table(parent: KeyDomain | None, child: Any, expected: Any) -> None:
    minted = fk_remap_source(child, parent)
    assert minted == expected
    assert type(minted) is type(expected)


def test_a_value_outside_the_parent_domain_keeps_its_own_type() -> None:
    """Child 2 under a bool parent can never equal a parent row's join token."""
    assert fk_remap_source(2, KeyDomain.BOOL) == 2
    assert type(fk_remap_source(2, KeyDomain.BOOL)) is int


def test_column_domain_of_columns_and_types() -> None:
    import pyarrow as pa

    assert column_key_domain(pd.Series([True, False])) is KeyDomain.BOOL
    assert column_key_domain(pd.Series([1, 2])) is KeyDomain.INT
    assert column_key_domain(pd.Series([1.5])) is KeyDomain.FLOAT
    assert column_key_domain(pd.Series(["a"])) is KeyDomain.TEXT
    assert column_key_domain(pd.Series(["a", 1])) is None
    assert column_key_domain(pd.Series(pd.to_datetime(["2024-01-01"]))) is KeyDomain.TS_NAIVE
    assert column_key_domain(pd.Series(pd.to_datetime(["2024-01-01"], utc=True))) is None
    assert column_key_domain(pa.bool_()) is KeyDomain.BOOL
    assert column_key_domain(pa.uint8()) is KeyDomain.INT
    assert column_key_domain(pa.float32()) is KeyDomain.FLOAT
    assert column_key_domain(pa.large_string()) is KeyDomain.TEXT
    assert column_key_domain(pa.timestamp("us")) is KeyDomain.TS_NAIVE
    assert column_key_domain(pa.timestamp("us", tz="UTC")) is None
    assert column_key_domain(pa.date32()) is None
