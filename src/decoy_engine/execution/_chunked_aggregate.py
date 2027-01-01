"""Roll per-chunk results of the chunked mask route up into one full-frame-shaped result.

Split out of `_chunked.py` (module-size budget); `_chunked` re-exports both names.
"""

from __future__ import annotations

import dataclasses
from collections import Counter
from typing import Any

from decoy_engine import reasons
from decoy_engine.execution._strategies._text_mask import by_detector_text

__all__ = [
    "CHUNK_SUMMED_WARNING_CODES",
    "aggregate_chunk_timings",
    "aggregate_chunk_warnings",
    "fold_warnings",
]

# Warnings that count rows or spans and whose counts add up over the chunks: every integer of the
# detail is such a number, also inside a mapping. The merged warning is the full-frame one.
CHUNK_SUMMED_WARNING_CODES: frozenset[str] = frozenset(
    {reasons.warning.GEO_GENERALIZE_CASCADE, reasons.warning.GEO_GENERALIZE_ZIP_UNREADABLE}
)
# The fold also adds up this one. It stays out of the set above, which is what the mixed lane
# admits a column by, and that admission does not change here.
_ADDED_IN_THE_FOLD = CHUNK_SUMMED_WARNING_CODES | {reasons.warning.TEXT_MASK_SUB_FLOOR_SPAN_HANDLED}


def _added(old: Any, new: Any) -> Any:
    """`old` with the counts of `new` added; `old` and `new` name the same column."""
    detail = dict(old.detail)
    for key, value in new.detail.items():
        if type(value) is int:
            detail[key] = detail.get(key, 0) + value
        elif isinstance(value, dict):
            detail[key] = dict(Counter(detail.get(key)) + Counter(value))
        else:
            detail[key] = value
    if "by_detector" in detail:
        detail["by_detector"] = by_detector_text(detail["counts"])
    return dataclasses.replace(old, detail=detail)


def fold_warnings(seen: list[Any], result: Any) -> None:
    """Add one chunk's warnings of one table to `seen`, which keeps first-emission order.

    An equal warning is kept once (equality, because a detail is unhashable); a counting one
    (`_ADDED_IN_THE_FOLD`) adds its counts to the column's first."""
    for warning in result.warnings:
        if warning.code in _ADDED_IN_THE_FOLD:
            same = [
                i
                for i, w in enumerate(seen)
                if (w.code, w.column) == (warning.code, warning.column)
            ]
            if same:
                seen[same[0]] = _added(seen[same[0]], warning)
                continue
        if warning not in seen:
            seen.append(warning)


def aggregate_chunk_warnings(chunk_results: list[Any]) -> tuple[Any, ...]:
    """Order-stable union of per-chunk QualityWarnings (`fold_warnings`).

    The same warning re-emitted by every chunk (they all run the same
    plan) collapses to one, exactly what the full-frame run would have
    emitted; genuinely distinct warnings keep first-emission order.
    Equality-based dedup because QualityWarning carries a dict detail
    (unhashable); warning counts are tiny, so O(n^2) is irrelevant.
    """
    seen: list[Any] = []
    for result in chunk_results:
        fold_warnings(seen, result)
    return tuple(seen)


def aggregate_chunk_timings(chunk_results: list[Any]) -> tuple[Any, ...]:
    """Coarse per-(strategy, column) rollup of per-chunk timing records.

    Elapsed times sum (the chunks really ran serially); memory deltas
    take the max, because per-chunk peaks measure the same bounded
    working set repeatedly -- summing them would fabricate a peak no run
    ever had. One record per (strategy, column), the same shape the
    full-frame result carries.
    """
    from decoy_engine.instrumentation.timing import StrategyTimingRecord

    order: list[tuple[str, str]] = []
    elapsed: dict[tuple[str, str], float] = {}
    peak: dict[tuple[str, str], int] = {}
    for result in chunk_results:
        for record in result.timings:
            key = (record.strategy_type, record.column)
            if key not in elapsed:
                order.append(key)
                elapsed[key] = 0.0
                peak[key] = 0
            elapsed[key] += record.elapsed_ms
            peak[key] = max(peak[key], record.peak_memory_delta_kb)
    return tuple(
        StrategyTimingRecord(
            strategy_type=strategy,
            column=column,
            elapsed_ms=elapsed[(strategy, column)],
            peak_memory_delta_kb=peak[(strategy, column)],
        )
        for strategy, column in order
    )
