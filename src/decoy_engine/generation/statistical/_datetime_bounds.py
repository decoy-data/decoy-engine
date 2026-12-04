"""The one admission of a fitted datetime's `min` and `max` bound.

Window admission, the plan-compile check and the sampler all read the bound through this module,
so a bound one of them accepts is a bound every other accepts, on every Python version. A bound
the sampler cannot hold is refused before any draw:

- more than microsecond precision: Python 3.10 refuses the text and 3.11 truncates it, which put
  a draw below the fitted minimum;
- a UTC offset: an aware bound cannot be compared with the naive draw, so the draw failed with an
  uncoded ``TypeError``.

Messages name the bound (`min` or `max`) and never its value.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Any

from decoy_engine.contracts.distribution_snapshot import MAX_BIN_YEAR
from decoy_engine.generation.statistical.sentinel_draw import open_spans

TICKS_PER_DAY = 86_400_000_000


class BoundProblem(Enum):
    """Why a fitted datetime bound cannot be sampled. The value is the refusal's own text."""

    UNPARSEABLE = "datetime {bound} is missing or unparseable"
    AWARE = "timezone-aware datetime bound"
    PRECISION = "datetime {bound} has more than microsecond precision"

    def text(self, bound: str) -> str:
        return self.value.format(bound=bound)


# A fraction of more than six digits on the clock part of the text.
_FINE_FRACTION = re.compile(r"[T ]\d{2}:\d{2}:\d{2}[.,]\d{7,}")


def bound_problem(stats: Mapping[str, Any], bound: str) -> BoundProblem | None:
    """What stops `stats[bound]` from being sampled, or None when it can be."""
    if bound not in stats:
        return BoundProblem.UNPARSEABLE
    text = str(stats[bound])
    if _FINE_FRACTION.search(text) is not None:
        return BoundProblem.PRECISION
    if text.endswith(("Z", "z")):
        return BoundProblem.AWARE  # Python 3.10 cannot parse the suffix; 3.11 reads it as UTC
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return BoundProblem.UNPARSEABLE
    return BoundProblem.AWARE if parsed.tzinfo is not None else None


_UNREADABLE = "datetime bound is unparseable"


def parse_bound(stats: Mapping[str, Any], bound: str) -> datetime:
    """The naive datetime of a bound, or a fixed refusal text that never holds the bound itself."""
    parsed = None
    try:
        parsed = datetime.fromisoformat(str(stats[bound]))
    except (ValueError, KeyError):
        pass  # refused below, outside the handler, so the text of the bound is not chained
    if parsed is None:
        raise ValueError(_UNREADABLE) from None
    return parsed


_MICRO = timedelta(microseconds=1)


def to_ticks(moment: datetime) -> int:
    """Whole microseconds since `datetime.min`, so a draw works in integers."""
    return (moment - datetime.min) // _MICRO


def from_ticks(ticks: int) -> datetime:
    return datetime.min + timedelta(microseconds=ticks)


def bucket_window(bucket: Any, low: datetime, high: datetime) -> tuple[int, int]:
    """The closed tick window of one year range, clamped to the fitted bounds `low..high`."""
    first = datetime(bucket.start_year, 1, 1)
    last = (
        datetime(bucket.end_year + 1, 1, 1) - _MICRO
        if bucket.end_year < MAX_BIN_YEAR
        else datetime.max
    )
    return to_ticks(max(first, low)), to_ticks(min(last, high))  # empty when it lies outside


def bucket_spans(
    bucket: Any, low: datetime, high: datetime, declared: Iterable[date]
) -> list[tuple[int, int]]:
    """The ticks of one year range that are not on a declared day."""
    first, last = bucket_window(bucket, low, high)
    days = (d.toordinal() - 1 for d in declared)
    return open_spans(first, last, days, TICKS_PER_DAY)


def has_closed_bucket(
    buckets: Iterable[Any], low: datetime, high: datetime, declared: frozenset[date]
) -> bool:
    """True when a bucket the fit gave weight has no tick left once the declared days are cut."""
    return any(
        not bucket_spans(b, low, high, declared) for b in buckets if b.count > 0 and declared
    )
