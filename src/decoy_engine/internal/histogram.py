"""Histogram counts over a numeric range, split out of `pandas_compat` to hold its module-size budget."""

from __future__ import annotations

from typing import Any

import numpy as np

# numpy refuses a bin count for a range that is too narrow (1e15 plus noise) or too wide (+-1e308).
_REFUSED = (ValueError, IndexError)


def _right_closed_histogram(
    values: np.ndarray[Any, np.dtype[np.float64]], bins: int, lo: float, hi: float
) -> tuple[Any, Any]:
    """`bins` equal-width bins over `[lo, hi]`, each `(left, right]` and `lo` in the first.

    This is the `pd.cut(include_lowest=True)` rule. When `hi - lo` is finite the edges are
    exactly `np.linspace(lo, hi, bins + 1)`, as in pandas, so a value on a boundary lands in
    the same bin. Only when `hi - lo` overflows (`[-max, max]`) is each edge `lo*(1-t) + hi*t`,
    which never passes float max, with the edges kept nondecreasing. Edges may repeat when the
    range sits at the float floor; the counts still add up.
    """
    if np.isfinite(hi - lo):
        edges = np.linspace(lo, hi, bins + 1)
    else:
        t = np.linspace(0.0, 1.0, bins + 1)
        edges = np.maximum.accumulate(lo * (1.0 - t) + hi * t)
        edges[0], edges[-1] = lo, hi
    codes = np.clip(np.searchsorted(edges, values, side="left") - 1, 0, bins - 1)
    return np.bincount(codes, minlength=bins), edges


def histogram_for_range(
    values: np.ndarray[Any, np.dtype[np.float64]],
    bins: int,
    lo: float,
    hi: float,
    *,
    right_closed: bool = False,
) -> tuple[Any, Any]:
    """Counts and edges over `[lo, hi]`; fewer bins than asked when numpy refuses `bins`.

    A snapshot must not crash on such a column. No error text is kept, so no cell can leak.
    `right_closed` counts as `pd.cut` does and always returns exactly `bins` bins.
    """
    with np.errstate(all="ignore"):
        if right_closed:
            return _right_closed_histogram(values, bins, lo, hi)
        try:
            return np.histogram(values, bins=bins, range=(lo, hi))
        except _REFUSED:
            pass
        good, bad = 1, bins  # `bad` is refused; bisect for the largest accepted count below it
        while bad - good > 1:
            mid = (good + bad) // 2
            try:
                np.histogram(values, bins=mid, range=(lo, hi))
                good = mid
            except _REFUSED:
                bad = mid
        try:
            return np.histogram(values, bins=good, range=(lo, hi))
        except _REFUSED:
            return np.array([values.size]), np.array([lo, hi])
