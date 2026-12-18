"""The REMAP key allowlist: `remap_key_class` admits exactly the declared pairs, nothing else."""

from __future__ import annotations

import itertools

import pyarrow as pa
import pytest

from decoy_engine.internal.key_domain import REMAP_KEY_PAIRS, KeyDomain, remap_key_class

UNITS = ("s", "ms", "us", "ns")
INTS = (
    pa.int8(),
    pa.int16(),
    pa.int32(),
    pa.int64(),
    pa.uint8(),
    pa.uint16(),
    pa.uint32(),
    pa.uint64(),
)
UNIVERSE: list[pa.DataType] = [
    pa.bool_(),
    *INTS,
    pa.float32(),
    pa.float64(),
    pa.string(),
    pa.large_string(),
    *(pa.timestamp(u) for u in UNITS),
    *(pa.timestamp(u, tz="UTC") for u in UNITS),
    pa.timestamp("us", tz="Europe/Paris"),
    pa.date32(),
    pa.date64(),
    pa.decimal128(10, 2),
    pa.decimal128(12, 3),
    pa.binary(),
    pa.null(),
]


def _expected(parent: pa.DataType, child: pa.DataType) -> bool:
    """The allowlist written out as the table, independent of the code under test."""
    if pa.types.is_null(parent) or pa.types.is_null(child):
        return True
    both = (parent, child)
    if all(pa.types.is_boolean(t) for t in both):
        return True
    if all(pa.types.is_integer(t) for t in both):
        return True
    if all(pa.types.is_floating(t) for t in both):
        return True
    if all(pa.types.is_string(t) or pa.types.is_large_string(t) for t in both):
        return True
    if all(pa.types.is_timestamp(t) and t.tz is None for t in both):
        return True
    identical_only = (
        pa.types.is_date32(parent)
        or pa.types.is_decimal(parent)
        or (pa.types.is_timestamp(parent) and parent.tz is not None)
    )
    return identical_only and parent == child


@pytest.mark.parametrize(
    ("parent", "child"), list(itertools.product(UNIVERSE, UNIVERSE)), ids=lambda t: str(t)
)
def test_table_is_the_whole_allowlist(parent: pa.DataType, child: pa.DataType) -> None:
    assert (remap_key_class(parent, child) is not None) is _expected(parent, child)


def test_a_dictionary_type_is_judged_by_its_value_type() -> None:
    assert remap_key_class(pa.dictionary(pa.int8(), pa.string()), pa.string()) is KeyDomain.TEXT
    assert remap_key_class(pa.dictionary(pa.int8(), pa.string()), pa.int64()) is None


def test_the_pairs_are_same_class_only() -> None:
    assert all(parent is child for parent, child in REMAP_KEY_PAIRS)
