"""Per-column distribution builders for the column profiler (F11c split).

Build the small Distribution summaries (numeric bins, decade bins, top-k
categorical, detector match-rate, freetext length buckets) shown per column.
Self-contained; imported back into profiler.py via _build_distribution.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Collection
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final

import numpy as np
import pandas as pd

from decoy_engine.contracts.calendar_dates import (
    day_parts,
    holds_calendar_dates,
    parse_source_dates,
)
from decoy_engine.contracts.distribution_snapshot import MAX_SAMPLED_YEAR
from decoy_engine.detection.types import DetectorMatch
from decoy_engine.internal.pandas_compat import histogram_for_range, parse_source_numbers
from decoy_engine.profiling._value_redaction import MIN_RELEASE_COUNT, Rule
from decoy_engine.profiling.types import Distribution

# Cardinality threshold for "categorical" object columns. Below this we group
# by value and show top-10 + other; above it we treat the column as freetext
# or pattern-shaped depending on whether a detector fired. Deliberately
# independent of quality/snapshot.py's fit-time CATEGORICAL_DISTINCT_CAP
# (HC-5 D4): this is a profiler-chart display concern, not the fit source of
# truth, so it is not imported from there even though the value matches.
_PROFILE_CATEGORICAL_DISTINCT_CAP = 30
# A categorical share is rounded to 0.1 percent, so the true share is within this many percent
# of it. A plain profile document reads it as the margin when it bounds a label's row count.
SHARE_ROUNDING_MARGIN: Final = Decimal("0.05")
# The categorical chart keeps this many labels and sums the rest under `OTHER_LABEL`.
CATEGORICAL_TOP_LABELS: Final = 10
OTHER_LABEL: Final = "other"
# The four length buckets a free-text distribution is labelled with, in order.
FREETEXT_BUCKET_LABELS: Final = ("<20", "20-50", "50-100", ">100")


def _edge_label(left: float, right: float) -> str:
    """Label one bin: whole numbers when it spans more than 1 unit, else two decimals."""
    if not (math.isfinite(left) and math.isfinite(right)):
        # pd.cut widens the range, so an edge can pass float max and has no int form.
        return f"{left:.6g}-{right:.6g}"
    if (right - left) >= 1:
        return f"{int(left)}-{int(right)}"
    return f"{left:.2f}-{right:.2f}"


def _bin_counts_and_labels(series: pd.Series) -> tuple[list[int], list[str]]:
    """10 bins and labels from the shared histogram, for a range `pd.cut` cannot label."""
    values = series.to_numpy(dtype=float)
    counts, edges = histogram_for_range(
        values, 10, float(values.min()), float(values.max()), right_closed=True
    )
    # Python's round() leaves a large finite edge alone; a tiny edge rounds to zero.
    rounded = [round(float(e), 3) for e in edges]
    return [int(c) for c in counts], [_edge_label(lo, hi) for lo, hi in pairwise(rounded)]


def _distribution_numeric(non_null: pd.Series) -> Distribution | None:
    """10 equal-width bins between min and max, with counts + min/max/mean."""
    series = parse_source_numbers(non_null).dropna()
    series = series[np.isfinite(series.to_numpy(dtype=float))]  # pd.cut rejects inf
    if len(series) == 0:
        return None
    # When all values are identical pd.cut errors on zero range - fall back to
    # a single-bin histogram so the renderer still has something to show.
    if series.min() == series.max():
        return Distribution(
            kind="numeric",
            data=[float(len(series))],
            labels=[str(series.iloc[0])],
            min=str(series.min()),
            max=str(series.max()),
            mean=round(float(series.mean()), 4),
        )
    try:
        binned = pd.cut(series, bins=10, include_lowest=True)
        bin_counts = binned.value_counts().sort_index()
        data = [int(c) for c in bin_counts.values]
        labels = [_edge_label(iv.left, iv.right) for iv in bin_counts.index]
        # pd.cut widens the outer edges by 0.1 percent, which can pass float max to +-inf.
        finite_edges = all(
            math.isfinite(iv.left) and math.isfinite(iv.right) for iv in bin_counts.index
        )
        charted = len(data) == 10 and sum(data) == len(series) and finite_edges
    except ValueError:
        charted = False
    if not charted:
        # pd.cut's label builder rounds an edge near the float floor (a subnormal edge) to a
        # non-finite value. It then raises, or returns no bins at all. Chart from codes and edges.
        data, labels = _bin_counts_and_labels(series)
    return Distribution(
        kind="numeric",
        data=[float(d) for d in data],
        labels=labels,
        min=str(series.min()),
        max=str(series.max()),
        mean=round(float(series.mean()), 4),
    )


def _iso_day(stamp: pd.Timestamp) -> str:
    """`YYYY-MM-DD` from the fields, because `Timestamp.date()` stops at year 9999."""
    return f"{stamp.year:04d}-{stamp.month:02d}-{stamp.day:02d}"


def _distribution_calendar_dates(non_null: pd.Series) -> Distribution:
    """Decade bins on `datetime.date` cells, read by calendar day so year 9999 is counted."""
    decades, per_decade = np.unique((day_parts(non_null)[0] // 10) * 10, return_counts=True)
    cells = non_null.tolist()
    return Distribution(
        kind="date",
        data=[float(c) for c in per_decade],
        labels=[f"{int(d)}s" for d in decades],
        min=min(cells).isoformat(),
        max=max(cells).isoformat(),
    )


def _distribution_date(non_null: pd.Series) -> Distribution | None:
    """Decade bins on parsed date values."""
    if holds_calendar_dates(non_null):
        return _distribution_calendar_dates(non_null)
    coerced = parse_source_dates(non_null).dropna()
    if len(coerced) == 0:
        return None
    decades = (coerced.dt.year // 10) * 10
    by_decade = decades.value_counts().sort_index()
    return Distribution(
        kind="date",
        data=[float(c) for c in by_decade.values],
        labels=[f"{int(d)}s" for d in by_decade.index],
        min=_iso_day(coerced.min()),
        max=_iso_day(coerced.max()),
    )


def _distribution_categorical(non_null: pd.Series, total_rows: int) -> Distribution | None:
    """Top-10 + 'other' as percent of column."""
    if total_rows == 0 or len(non_null) == 0:
        return None
    vc = non_null.value_counts()
    top = vc.head(CATEGORICAL_TOP_LABELS)
    other = int(vc.iloc[CATEGORICAL_TOP_LABELS:].sum()) if len(vc) > CATEGORICAL_TOP_LABELS else 0
    data = [round(float(c) / total_rows * 100, 1) for c in top.values]
    labels = [str(v) for v in top.index]
    if other > 0:
        data.append(round(other / total_rows * 100, 1))
        labels.append(OTHER_LABEL)
    return Distribution(kind="categorical", data=data, labels=labels)


def _distribution_pattern(non_null: pd.Series, winning: DetectorMatch) -> Distribution:
    """3 buckets for detector-fired columns: matches / no-match / null is 0
    here because we operate on non_null. Reported as pct of non-null."""
    n = len(non_null)
    matches = round(winning.match_rate * 100, 1)
    miss = round(100.0 - matches, 1) if matches < 100.0 else 0.0
    return Distribution(
        kind="pattern",
        data=[matches, miss],
        labels=[f"matches {winning.detector_id}", "doesn't match"],
        min=None,
        max=str(n),
    )


def _distribution_freetext(non_null: pd.Series) -> Distribution | None:
    """Length buckets <20 / 20-50 / 50-100 / >100 chars."""
    if len(non_null) == 0:
        return None
    lens = non_null.astype(str).str.len()
    counts = [
        int((lens < 20).sum()),
        int(((lens >= 20) & (lens < 50)).sum()),
        int(((lens >= 50) & (lens < 100)).sum()),
        int((lens >= 100).sum()),
    ]
    return Distribution(
        kind="freetext",
        data=[float(c) for c in counts],
        labels=list(FREETEXT_BUCKET_LABELS),
        min=str(int(lens.min())),
        max=str(int(lens.max())),
        mean=round(float(lens.mean()), 1),
    )


def _build_distribution(
    series: pd.Series,
    inferred_type: str,
    detector_matches: list[DetectorMatch],
    distinct_count: int,
    total_rows: int,
) -> Distribution | None:
    """Pick a distribution shape based on dtype + cardinality + detector hits."""
    non_null = series.dropna()
    if len(non_null) == 0:
        return None

    if inferred_type in ("integer", "float"):
        return _distribution_numeric(non_null)

    # Native datetime columns map directly to date bins.
    if inferred_type == "date":
        return _distribution_date(non_null)

    if inferred_type == "string":
        # Categorical when low cardinality regardless of detector - value-set is
        # the most useful summary at that scale.
        if distinct_count > 0 and distinct_count <= _PROFILE_CATEGORICAL_DISTINCT_CAP:
            return _distribution_categorical(non_null, total_rows)
        # If a detector fired, surface match-rate buckets; the user wants to
        # see "97.8% of values look like SSN" at a glance.
        if detector_matches:
            return _distribution_pattern(non_null, detector_matches[0])
        # Otherwise the column is high-cardinality free-form text.
        return _distribution_freetext(non_null)

    return None


def _k_tail_quantiles(quantiles: dict[str, float], finite_count: int) -> dict[str, float]:
    """Keep `pNN` only when K rows lie on each side, so type 7 interpolation reads no tail cell."""
    floor = 100 * MIN_RELEASE_COUNT
    return {
        key: value
        for key, value in quantiles.items()
        if int(key[1:]) * finite_count >= floor and (100 - int(key[1:])) * finite_count >= floor
    }


def _kept_year_edge(rule: Rule, stats: dict[str, Any]) -> str:
    """The first or last instant of the folded ranges, so a draw is never clamped at a bound."""
    ranges = stats["year_bins"]
    if rule is Rule.KEPT_YEAR_START:
        return f"{ranges[0]['start_year']:04d}-01-01T00:00:00"
    return f"{ranges[-1]['end_year']:04d}-12-31T23:59:59.999999"


# A string column whose median label has this many words reads as sentences, so it is free text.
FREETEXT_MIN_WORDS: Final = 3


def labels_read_as_sentences(labels: Collection[str]) -> bool:
    """True when the median distinct label has `FREETEXT_MIN_WORDS` or more words.

    The one free-text test: a short string column that passes it is written as free text, never
    as categorical. `labels` are the distinct cells as strings.
    """
    return bool(labels) and (
        statistics.median(len(label.split()) for label in labels) >= FREETEXT_MIN_WORDS
    )


FAR_YEAR_FLAG: Final = "past_sampled_years"


def has_far_year(stats: dict[str, Any]) -> bool:
    """True when a live one-year bin lies past the last year a window can sample (read before folding)."""
    return any(b["year"] > MAX_SAMPLED_YEAR for b in stats.get("year_bins") or ())


def mark_far_year(stats: dict[str, Any], far: bool) -> None:
    """Fold and top coding hide a far year, so record only that one existed.

    Window admission reads the flag, so redaction cannot turn a refusal into an admission.
    """
    if far:
        stats[FAR_YEAR_FLAG] = True


def _is_bool(non_null: pd.Series) -> bool:
    """A bool dtype, or an object column of bools (what a CSV with blanks reads as)."""
    if pd.api.types.is_bool_dtype(non_null):
        return True
    return bool(
        non_null.dtype == object
        and len(non_null) > 0
        and non_null.map(lambda cell: isinstance(cell, (bool, np.bool_))).all()
    )
