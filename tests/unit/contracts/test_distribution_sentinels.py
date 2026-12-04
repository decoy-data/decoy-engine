"""DATE-RANGE-SENTINEL S7: the stored `stats.sentinels` block of a distribution snapshot.

One strict contract is shared by the writer and every reader. A refusal never quotes a date or a
count."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from decoy_engine.contracts.distribution_sentinels import (
    SentinelCount,
    decode_sentinels,
    encode_sentinels,
    parse_declared_days,
)

V2 = "distribution-snapshot/v2"


def _stats(entries: Any, *, ordinary: int = 6) -> dict[str, Any]:
    return {
        "min": "2020-01-01T00:00:00",
        "max": "2020-12-31T00:00:00",
        "year_bins": [{"start_year": 2020, "end_year": 2020, "count": ordinary}],
        "sentinels": entries,
    }


GOOD = [{"date": "9999-12-31", "count": 4}]


def test_encode_sorts_and_writes_canonical_days() -> None:
    out = encode_sentinels(
        [SentinelCount(date(9999, 12, 31), 4), SentinelCount(date(1900, 1, 1), 0)]
    )
    assert out == [{"date": "1900-01-01", "count": 0}, {"date": "9999-12-31", "count": 4}]


def test_encode_refuses_a_duplicate_day() -> None:
    with pytest.raises(ValueError, match="sentinel"):
        encode_sentinels([SentinelCount(date(2000, 1, 1), 1), SentinelCount(date(2000, 1, 1), 2)])


def test_decode_round_trips_and_absent_block_is_none() -> None:
    got = decode_sentinels(V2, _stats(GOOD), non_null_count=10)
    assert got == (SentinelCount(date(9999, 12, 31), 4),)
    stats = _stats(GOOD)
    del stats["sentinels"]
    assert decode_sentinels(V2, stats, non_null_count=6) is None


def test_decode_accepts_an_all_sentinel_column_with_no_ordinary_bins() -> None:
    stats = {"sentinels": [{"date": "9999-12-31", "count": 7}]}
    got = decode_sentinels(V2, stats, non_null_count=7)
    assert got == (SentinelCount(date(9999, 12, 31), 7),)


BAD = {
    "not_a_list": ("nope", 10),
    "dup_day": ([GOOD[0], GOOD[0]], 14),
    "non_canonical_day": ([{"date": "9999-12-31T00:00:00", "count": 4}], 10),
    "short_day": ([{"date": "2020-1-1", "count": 4}], 10),
    "impossible_day": ([{"date": "2020-02-30", "count": 4}], 10),
    "bool_count": ([{"date": "9999-12-31", "count": True}], 7),
    "str_count": ([{"date": "9999-12-31", "count": "4"}], 10),
    "float_count": ([{"date": "9999-12-31", "count": 4.0}], 10),
    "negative_count": ([{"date": "9999-12-31", "count": -1}], 5),
    "extra_key": ([{"date": "9999-12-31", "count": 4, "x": 1}], 10),
    "total_over_non_null": (GOOD, 9),
    "ordinary_mass_mismatch": (GOOD, 11),
}


@pytest.mark.parametrize("name", BAD)
def test_decode_refuses_a_forged_block_value_free(name: str) -> None:
    entries, non_null = BAD[name]
    with pytest.raises(ValueError) as caught:
        decode_sentinels(V2, _stats(entries), non_null_count=non_null)
    text = str(caught.value)
    assert "sentinels" in text
    assert "9999" not in text and "2020" not in text
    assert caught.value.__cause__ is None


@pytest.mark.parametrize("bad_total", [True, "10", 10.5, -1])
def test_decode_refuses_an_ill_typed_non_null_count(bad_total: Any) -> None:
    with pytest.raises(ValueError):
        decode_sentinels(V2, _stats(GOOD), non_null_count=bad_total)


def test_parse_declared_days_reads_iso_literals_sorted_and_unique() -> None:
    assert parse_declared_days(["9999-12-31", "1900-01-01", "9999-12-31"]) == (
        date(1900, 1, 1),
        date(9999, 12, 31),
    )


@pytest.mark.parametrize(
    "raw",
    [
        "9999-12-31",
        [],
        [20200101],
        ["2020-1-1"],
        ["2020-02-30"],
        [None],
        {"a": 1},
        [date(2020, 1, 1)],
    ],
)
def test_parse_declared_days_refuses_anything_else_value_free(raw: Any) -> None:
    with pytest.raises(ValueError) as caught:
        parse_declared_days(raw)
    assert "2020" not in str(caught.value) and "9999" not in str(caught.value)
