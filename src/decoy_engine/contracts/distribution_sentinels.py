"""The stored `stats.sentinels` block of a datetime column in a distribution snapshot.

A fit that was told which calendar dates are sentinels (`9999-12-31`, `1900-01-01`) counts each
one exactly and keeps it out of the ordinary range and year bins. The block lists every declared
day, a zero count included, so a zero proves the fit checked that declaration:

    "sentinels": [{"date": "9999-12-31", "count": 400}]

This module is the only place that writes, reads or checks that block, so the writer, the spec
loader, the plan pin and the distribution generator hold one rule. A refusal is a fixed-text
``ValueError`` that quotes no date and no count.

The block lives inside ``distribution-snapshot/v2``. A reader from before this field reads only
the ordinary bins, so it cannot emit the recorded day; an all-sentinel column gives it nothing to
sample.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from decoy_engine.contracts.distribution_snapshot import (
    SCHEMA_VERSION_V2,
    DatetimeBucket,
    decode_datetime_buckets,
)

SENTINELS_KEY = "sentinels"

_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_BAD_BLOCK = "the stats.sentinels block is malformed or inconsistent with the column counts"
_BAD_DECLARATION = "preserve_values must be a non-empty list of ISO dates (YYYY-MM-DD)"


@dataclass(frozen=True)
class SentinelCount:
    """One declared calendar day and the number of non-null rows the fit found on it."""

    day: date
    count: int


class _StoredSentinel(BaseModel):
    """The stored entry. Strict: a bool, string or float is not a count."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    date: str
    count: int = Field(ge=0)


_LIST = TypeAdapter(list[_StoredSentinel])


def _read_day(text: str) -> date | None:
    """The calendar day of a canonical `YYYY-MM-DD` string, else None."""
    if _DAY.fullmatch(text) is None:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_declared_days(raw: Any) -> tuple[date, ...]:
    """The declared sentinel days of a fit or generation request, sorted and unique.

    Accepts a non-empty list or tuple of ISO date strings; anything else is refused with fixed text.
    """
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError(_BAD_DECLARATION)
    days: set[date] = set()
    for entry in raw:
        day = _read_day(entry) if isinstance(entry, str) else None
        if day is None:
            raise ValueError(_BAD_DECLARATION)
        days.add(day)
    return tuple(sorted(days))


def encode_sentinels(counts: Sequence[SentinelCount]) -> list[dict[str, Any]]:
    """The only writer of the block: entries sorted by day, each day once."""
    days = [c.day for c in counts]
    if len(set(days)) != len(days):
        raise ValueError(_BAD_BLOCK)
    failed = False
    try:
        rows = [
            _StoredSentinel.model_validate({"date": c.day.isoformat(), "count": c.count})
            for c in sorted(counts, key=lambda c: c.day)
        ]
    except ValidationError:
        failed = True
    if failed:
        # Outside the handler: Pydantic's text quotes the input.
        raise ValueError(_BAD_BLOCK)
    return [r.model_dump() for r in rows]


def _bad() -> ValueError:
    return ValueError(_BAD_BLOCK)


def _checked(
    stats: Mapping[str, Any], non_null_count: Any, ordinary: int | float
) -> tuple[SentinelCount, ...]:
    """The block of `stats` when it is well formed and its counts add up, else a refusal.

    Each day is a canonical ISO day and appears once; each count is a non-negative integer (a bool
    or a string is not one). The counts add up to no more than ``non_null_count`` and the ordinary
    year bins (``ordinary`` rows) hold exactly the rest, so a block cannot claim mass the column
    does not have.
    """
    ok = (
        isinstance(non_null_count, int)
        and not isinstance(non_null_count, bool)
        and non_null_count >= 0
        and isinstance(stats[SENTINELS_KEY], list)
    )
    entries = None
    if ok:
        try:
            entries = _LIST.validate_python(stats[SENTINELS_KEY])
        except ValidationError:
            entries = None
    days = [_read_day(e.date) for e in entries or ()]
    if entries is None or None in days or len(set(days)) != len(days):
        raise _bad()
    counts = tuple(
        SentinelCount(d, e.count) for d, e in zip(days, entries, strict=True) if d is not None
    )
    total = sum(c.count for c in counts)
    if total > non_null_count or ordinary != non_null_count - total:
        raise _bad()
    return counts


def decode_sentinels(
    schema_version: Any, stats: Mapping[str, Any], *, non_null_count: Any
) -> tuple[SentinelCount, ...] | None:
    """The block of a stored column's stats, checked, or None when the column has none.

    The block belongs to ``distribution-snapshot/v2``; the ordinary mass is read through the
    bucket decoder.
    """
    if SENTINELS_KEY not in stats:
        return None
    if schema_version != SCHEMA_VERSION_V2:
        raise _bad()
    failed = False
    try:
        buckets = decode_datetime_buckets(schema_version, stats)
    except ValueError:
        failed = True
    if failed:
        raise _bad()
    return _checked(stats, non_null_count, sum(b.count for b in buckets))


def decode_pinned_sentinels(
    stats: Mapping[str, Any], *, non_null_count: Any, buckets: Sequence[DatetimeBucket]
) -> tuple[SentinelCount, ...] | None:
    """`decode_sentinels` for a pinned spec, which holds its buckets already decoded."""
    if SENTINELS_KEY not in stats:
        return None
    return _checked(stats, non_null_count, sum(b.count for b in buckets))
