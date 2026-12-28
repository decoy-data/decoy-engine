"""`keys_can_match` gives the join's own answer for each pair of key types."""

from __future__ import annotations

import datetime as dt
import itertools
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.internal.fk_tokens import fk_key_value
from decoy_engine.internal.key_domain import keys_can_match

_DAY = dt.date(2026, 1, 2)
_NOON = dt.datetime(2026, 1, 2, 12)
_UTC = dt.timezone.utc
# Real values of each type, some of them equal across types: the join decides, not a list.
VALUES: dict[pa.DataType, list[Any]] = {
    pa.int8(): [0, 1, 7],
    pa.int64(): [0, 1, 7],
    pa.uint64(): [0, 1, 7],
    pa.float64(): [0.0, 7.0, 7.5],
    pa.decimal128(12, 2): [Decimal("0.00"), Decimal("7.00"), Decimal("7.50")],
    pa.decimal128(38, 0): [Decimal(0), Decimal(7)],
    pa.bool_(): [True, False],
    pa.string(): ["", "7", "True", "2026-01-02"],
    pa.large_string(): ["", "7"],
    pa.dictionary(pa.int32(), pa.string()): ["", "7"],
    pa.binary(): [b"", b"7", b"77", b"777"],
    pa.binary(2): [b"77"],
    pa.binary(3): [b"777"],
    pa.date32(): [_DAY],
    pa.date64(): [_DAY],
    pa.timestamp("us"): [_NOON, dt.datetime(2026, 1, 2)],
    pa.timestamp("ns"): [_NOON],
    pa.timestamp("us", tz="UTC"): [_NOON.replace(tzinfo=_UTC)],
    pa.timestamp("ms", tz="America/Chicago"): [_NOON.replace(tzinfo=_UTC)],
    pa.time64("us"): [dt.time(12)],
    pa.duration("s"): [dt.timedelta(seconds=7)],
}


@pytest.mark.parametrize(
    ("left", "right"), itertools.combinations_with_replacement(VALUES, 2), ids=str
)
def test_the_answer_is_the_one_real_keys_give(left: pa.DataType, right: pa.DataType) -> None:
    keys = [
        {fk_key_value(v) for v in pa.array(VALUES[t], type=t).to_pylist()} for t in (left, right)
    ]
    assert keys_can_match(left, right) is bool(keys[0] & keys[1])
    assert keys_can_match(right, left) is keys_can_match(left, right)


@pytest.mark.parametrize(
    "unknown", [pa.null(), pa.list_(pa.int64()), pa.struct([("a", pa.int8())])]
)
def test_an_empty_or_nested_type_is_not_judged(unknown: pa.DataType) -> None:
    for other in (pa.int64(), pa.string(), unknown):
        assert keys_can_match(unknown, other) is None
        assert keys_can_match(other, unknown) is None
