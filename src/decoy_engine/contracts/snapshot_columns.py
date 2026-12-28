"""Per-column statistics of a distribution snapshot that read the column's cells as dates or text.

Split from `quality/snapshot.py` for size. `datetime_stats` reads calendar days (`calendar_dates`),
so a `datetime.date` cell past the pandas range is counted and not dropped, and it separates the
declared sentinel days of a raw fit from the ordinary rows (DATE-RANGE-SENTINEL S7).
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.contracts.calendar_dates import (
    day_parts,
    day_text,
    holds_calendar_dates,
    parse_source_dates,
)
from decoy_engine.contracts.distribution_sentinels import SentinelCount, parse_declared_days
from decoy_engine.contracts.distribution_snapshot import DatetimeBucket, encode_datetime_buckets

# Determinism guard. Floating-point quantile / mean / std calculations can
# vary in the last few bits across BLAS builds; rounding to 12 places
# eliminates that without losing meaningful precision for downstream
# fidelity scoring (which tolerates several percent drift).
FLOAT_PRECISION = 12


def utc_naive_datetimes(series: pd.Series) -> pd.Series:
    """Datetimes of `series` with unparseable cells dropped and aware values as naive UTC.

    The rule `internal.pandas_compat.utc_naive_datetimes` states for the fit; repeated here
    because `contracts` cannot import `internal`.
    """
    stamps = parse_source_dates(series).dropna()
    if getattr(stamps.dtype, "tz", None) is not None:
        stamps = stamps.dt.tz_convert("UTC").dt.tz_localize(None)
    return stamps


def _wall_clock(series: pd.Series) -> pd.Series:
    """Datetimes as written, with a zone dropped rather than shifted; unparseable cells dropped."""
    stamps = parse_source_dates(series).dropna()
    if getattr(stamps.dtype, "tz", None) is not None:
        stamps = stamps.dt.tz_localize(None)
    return stamps


def round_stat(value: float) -> float:
    """Round to the snapshot's float precision; return 0.0 for non-finite.

    JSON does not encode NaN / +-Inf. Callers feed only finite values
    here (the non-finite filter sits in numeric_stats) but the round
    helper keeps the guard local to avoid future regressions.
    """
    if not math.isfinite(value):
        return 0.0
    return round(value, FLOAT_PRECISION)


def holds_dates(non_null: pd.Series) -> bool:
    """True for a datetime column or a column of plain `datetime.date` cells."""
    return bool(pd.api.types.is_datetime64_any_dtype(non_null) or holds_calendar_dates(non_null))


def declared_days_by_column(
    raw: Mapping[str, Sequence[str]] | None, columns: Collection[Any]
) -> dict[str, tuple[date, ...]]:
    """The declared sentinel days of each named column, or a value-free refusal.

    ``raw`` maps a column name to a non-empty list of ISO dates. A name that is not a column of
    the frame, a bare string or any other malformed entry is refused with fixed text.
    """
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise TypeError("preserve_values_by_column must map column names to lists of ISO dates")
    known = {str(c) for c in columns}
    out: dict[str, tuple[date, ...]] = {}
    for name, declared in raw.items():
        if name not in known:
            raise ValueError("preserve_values_by_column names a column that is not in the frame")
        out[str(name)] = parse_declared_days(declared)
    return out


def datetime_stats(
    non_null: pd.Series, declared: Sequence[date] = ()
) -> tuple[dict[str, Any], tuple[SentinelCount, ...]]:
    """Min, max and one-year bins of the ordinary rows, plus the count on each declared day.

    A declared day is matched by calendar date, whatever the time of day, and its rows are left out
    of the ordinary range and bins. With nothing declared this is the plain datetime fit.
    """
    calendar = holds_calendar_dates(non_null)
    if calendar:
        cells, wall = non_null, non_null
    else:
        # A declared day is the day the source wrote, so it is read before the UTC shift.
        cells, wall = utc_naive_datetimes(non_null), _wall_clock(non_null)
    if len(cells) == 0:
        return {}, tuple(SentinelCount(d, 0) for d in declared)
    years, months, days = day_parts(wall)
    on_sentinel = np.zeros(len(cells), dtype=bool)
    counts: list[SentinelCount] = []
    for d in declared:
        hit = (years == d.year) & (months == d.month) & (days == d.day)
        on_sentinel |= hit
        counts.append(SentinelCount(d, int(hit.sum())))
    if on_sentinel.any():
        keep = ~on_sentinel
        cells = cells[keep]
    if len(cells) == 0:
        return {}, tuple(counts)
    years, months, days = day_parts(cells)
    uniq, per_year = np.unique(years, return_counts=True)
    year_bins = [{"year": int(y), "count": int(c)} for y, c in zip(uniq, per_year, strict=True)]
    if calendar:
        order = np.lexsort((days, months, years))
        first, last = order[0], order[-1]
        low = f"{day_text(int(years[first]), int(months[first]), int(days[first]))}T00:00:00"
        high = f"{day_text(int(years[last]), int(months[last]), int(days[last]))}T00:00:00"
    else:
        low, high = cells.min().isoformat(), cells.max().isoformat()
    return {"min": low, "max": high, "year_bins": year_bins}, tuple(counts)


def one_year_ranges(columns: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each datetime column's year bins as v2 one-year ranges, so a raw fit holds one format."""
    for col in columns.values():
        stats = col["stats"]
        if col["kind"] == "datetime" and stats.get("year_bins"):
            stats["year_bins"] = encode_datetime_buckets(
                [DatetimeBucket(b["year"], b["year"], b["count"]) for b in stats["year_bins"]]
            )
    return columns


def freetext_stats(non_null: pd.Series, *, bins: int) -> dict[str, Any]:
    lens = non_null.astype(str).str.len().to_numpy(dtype=int)
    if lens.size == 0:
        return {}
    lo = int(lens.min())
    hi = int(lens.max())
    mean = float(lens.mean())
    std = float(lens.std(ddof=1)) if lens.size > 1 else 0.0
    if lo == hi:
        bin_edges = [lo, hi]
        bin_counts = [int(lens.size)]
    else:
        counts, edges = np.histogram(lens, bins=bins, range=(lo, hi))
        bin_edges = [round(float(e)) for e in edges]
        bin_counts = [int(c) for c in counts]
    return {
        "length": {
            "min": lo,
            "max": hi,
            "mean": round_stat(mean),
            "std": round_stat(std),
        },
        "length_bin_edges": bin_edges,
        "length_bin_counts": bin_counts,
    }
