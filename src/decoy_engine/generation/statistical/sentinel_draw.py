"""Draw rules for a fitted date column that carries declared sentinel days (DATE-RANGE-SENTINEL S7).

Two parts, both free of calendar arithmetic past `date.max`:

- the sentinel share: `sentinel_cuts`, `pick_sentinel` and `as_cell` say which declared day a
  uniform draw lands on, at the observed rate `count / non_null_count`;
- the ordinary share: `open_spans` and `place` map a uniform draw onto a closed window with each
  declared day cut out, so no draw is rejected and no bucket is ever reselected.

The spans are integer ticks (microseconds for the statistical sampler, nanoseconds for the vector
one), so a span has no float rounding and no `datetime` to overflow. A day is named by its number
on the caller's tick origin.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Any

import numpy as np

from decoy_engine.contracts.distribution_sentinels import SentinelCount

Span = tuple[int, int]  # closed: both ends are drawable ticks


def sentinel_cuts(
    sentinels: Sequence[SentinelCount], non_null_count: int
) -> list[tuple[date, float]]:
    """Each declared day with the cumulative probability at which its share ends.

    A zero-count day has no share and is left out. The last cut is 1.0 when the column holds only
    sentinels, so a uniform draw below 1.0 always lands on one of them.
    """
    cuts: list[tuple[date, float]] = []
    running = 0
    for entry in sentinels:
        if entry.count:
            running += entry.count
            cuts.append((entry.day, running / non_null_count))
    return cuts


def pick_sentinel(u: float, cuts: Sequence[tuple[date, float]]) -> date | None:
    """The declared day a uniform draw `u` selects, or None for an ordinary cell."""
    for day, upper in cuts:
        if u < upper:
            return day
    return None


def as_cell(day: date, *, day_resolution: bool) -> datetime | date:
    """A declared day as the sampler's cell: a `date` at day resolution, else midnight."""
    return day if day_resolution else datetime(day.year, day.month, day.day)


def open_spans(
    lo: int, hi: int, declared_day_numbers: Iterable[int], ticks_per_day: int
) -> list[Span]:
    """The closed window `lo..hi` minus every declared day, as ordered closed spans."""
    if lo > hi:
        return []
    spans: list[Span] = []
    start = lo
    for day in sorted(set(declared_day_numbers)):
        day_lo, day_hi = day * ticks_per_day, (day + 1) * ticks_per_day - 1
        if day_hi < start or day_lo > hi:
            continue
        if day_lo > start:
            spans.append((start, day_lo - 1))
        start = max(start, day_hi + 1)
    if start <= hi:
        spans.append((start, hi))
    return spans


def place(u: float, spans: Sequence[Span]) -> int:
    """The tick a uniform draw `u` in [0, 1) selects over the spans, end to end."""
    total = sum(b - a + 1 for a, b in spans)
    k = min(int(u * total), total - 1)
    for a, b in spans:
        width = b - a + 1
        if k < width:
            return a + k
        k -= width
    raise ValueError("no open span to place a draw in")


def place_many(u: np.ndarray[Any, Any], spans: Sequence[Span]) -> np.ndarray[Any, Any]:
    """`place` for an array of uniform draws, as int64 ticks.

    The widths are summed as Python ints: a window wider than about 292 years holds more
    nanoseconds than an int64, though every tick in it still fits one.
    """
    ends: list[int] = []
    total = 0
    for a, b in spans:
        total += b - a + 1
        ends.append(total)
    out = np.empty(len(u), dtype=np.int64)
    for i, draw in enumerate(u.tolist()):
        k = min(int(draw * total), total - 1)
        at = bisect_right(ends, k)
        out[i] = spans[at][0] + (k - (ends[at - 1] if at else 0))
    return out
