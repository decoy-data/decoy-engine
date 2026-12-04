"""The datetime branch of `sample_column`, split out for size.

Row `i` is seeded with `col_seed + start + i`, so a windowed read equals the same rows of a full
run. A spec without declared sentinels draws exactly as it always did. A spec with them first
draws one uniform number: below a declared day's cumulative share the cell is that day, and any
other cell takes the ordinary draw, redrawn while it lands on a declared day (Q3).
"""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.distribution_snapshot import MAX_BIN_YEAR
from decoy_engine.generation.statistical._cell_format import floor_datetime
from decoy_engine.generation.statistical._datetime_bounds import (
    bucket_spans,
    from_ticks,
    parse_bound,
)
from decoy_engine.generation.statistical.sentinel_draw import (
    as_cell,
    pick_sentinel,
    place,
    sentinel_cuts,
)

if TYPE_CHECKING:
    from decoy_engine.generation.statistical._spec import StatisticalSpec


def sample_datetime(
    spec: StatisticalSpec,
    n: int,
    rng: random.Random,
    *,
    col_seed: int,
    start: int,
    null_rate: float,
) -> list[Any]:
    """`n` datetimes for a fitted datetime `spec` (see `sample_column`)."""
    fmt = spec.cell_format
    buckets = spec.datetime_buckets or ()
    # Drop zero-weight bins before drawing: random.choices can round a draw up to the cumulative
    # total and land on a trailing zero-weight range, so a range admission ignored (weight 0, e.g.
    # 9999) could still be picked and crash the range end. Non-empty unless only sentinels remain.
    ranges = [b for b in buckets if b.count > 0]
    weights = [float(b.count) for b in ranges]
    ordinary = bool(ranges)
    lo = parse_bound(spec.stats, "min") if ordinary else datetime.min
    hi = parse_bound(spec.stats, "max") if ordinary else datetime.max
    cuts = sentinel_cuts(spec.sentinels or (), spec.non_null_count or 1)
    declared: frozenset[date] = frozenset(c.day for c in spec.sentinels or ())
    day_resolution = bool(fmt and fmt.resolution == "day")
    spans = [bucket_spans(b, lo, hi, declared) for b in ranges] if declared and ordinary else None
    out: list[Any] = []
    for i in range(n):
        rng.seed(col_seed + start + i)
        day = pick_sentinel(rng.random(), cuts) if cuts else None
        if day is not None:
            value: Any = as_cell(day, day_resolution=day_resolution)
        else:
            ts = _ordinary(rng, ranges, weights, lo, hi, spans)
            value = floor_datetime(ts, fmt.resolution, lo) if fmt and fmt.resolution else ts
        out.append(None if null_rate and rng.random() < null_rate else value)
    return out


def _ordinary(
    rng: random.Random,
    ranges: list[Any],
    weights: list[float],
    lo: datetime,
    hi: datetime,
    spans: list[list[tuple[int, int]]] | None,
) -> datetime:
    """One draw from the year ranges, clamped to the fitted bounds.

    With declared days the range is chosen once by its weight and the draw is placed on that
    range's open spans, so a declared day never moves weight to another year.
    """
    if spans is not None:
        chosen_at = rng.choices(range(len(ranges)), weights=weights, k=1)[0]
        return from_ticks(place(rng.random(), spans[chosen_at]))
    chosen = rng.choices(ranges, weights=weights, k=1)[0]
    year_start = datetime(chosen.start_year, 1, 1)
    # Uniform over the whole range, so a multi-year bucket spreads across its years.
    # The final calendar year ends at its last instant: year 10000 cannot be built.
    range_end = (
        datetime(chosen.end_year + 1, 1, 1) if chosen.end_year < MAX_BIN_YEAR else datetime.max
    )
    year_seconds = (range_end - year_start).total_seconds()
    return min(max(year_start + timedelta(seconds=rng.random() * year_seconds), lo), hi)
