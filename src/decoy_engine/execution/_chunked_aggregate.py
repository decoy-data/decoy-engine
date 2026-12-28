"""Roll per-chunk results of the chunked mask route up into one full-frame-shaped result.

Split out of `_chunked.py` (module-size budget); `_chunked` re-exports both names.
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Iterator
from contextvars import ContextVar
from typing import Any

from decoy_engine import reasons

__all__ = [
    "CHECKED_VALUES_METRIC",
    "CHUNK_COUNTED_WARNING_CODES",
    "CHUNK_SUMMED_WARNING_CODES",
    "aggregate_chunk_timings",
    "aggregate_chunk_warnings",
    "checked_values_metric",
    "counting_checked_values",
    "fold_warnings",
    "note_checked_values",
    "with_checked_totals",
]

# Warnings that count rows and whose counts add up over the chunks: every integer of the detail is
# a number of rows. The merged warning is the one that a full-frame run gives. The mixed route
# admits these.
CHUNK_SUMMED_WARNING_CODES: frozenset[str] = frozenset(
    {reasons.warning.GEO_GENERALIZE_CASCADE, reasons.warning.GEO_GENERALIZE_ZIP_UNREADABLE}
)
# Every warning that the chunked lane adds up. The mixed route declines the ones that are not in
# the set above.
CHUNK_COUNTED_WARNING_CODES: frozenset[str] = CHUNK_SUMMED_WARNING_CODES | frozenset(
    {
        reasons.warning.DATE_SHIFT_GROUP_VALUE_EMPTY,
        reasons.warning.EMAIL_MASK_MALFORMED_VALUES,
        reasons.warning.FPE_PARTIAL_PLAINTEXT_DISCLOSURE,
        reasons.warning.IP_PREFIX_MALFORMED_VALUES,
        reasons.warning.TEXT_MASK_SUB_FLOOR_SPAN_HANDLED,
        reasons.warning.TOP_CODE_GENERALIZED,
    }
)

# A share warning (`affected_values` of `total_values`) is raised only by a chunk with an affected
# value, so its total cannot come from the warnings. The producer reports the values it checked,
# per column, and each chunk result carries them under this `quality_metrics` key.
CHECKED_VALUES_METRIC = "checked_values"
_checked: ContextVar[dict[str, int] | None] = ContextVar("checked_values", default=None)


@contextlib.contextmanager
def counting_checked_values() -> Iterator[dict[str, int]]:
    """Collect the `note_checked_values` calls of one chunk."""
    counts: dict[str, int] = {}
    token = _checked.set(counts)
    try:
        yield counts
    finally:
        _checked.reset(token)


def checked_values_metric(counts: dict[str, int]) -> dict[str, Any]:
    """The `quality_metrics` entry of one chunk's checked values; none when nothing was checked."""
    return {CHECKED_VALUES_METRIC: counts} if counts else {}


def note_checked_values(column: str, values: int) -> None:
    """Report that a share warning of `column` is taken over `values` values. A no-op unless the
    chunked lane is collecting. A chunk masks a column once, so a second report replaces."""
    counts = _checked.get()
    if counts is not None:
        counts[column] = values


def _added(old: Any, new: Any) -> Any:
    """`old` with the row counts of `new` added; `old` and `new` name the same column."""
    detail = dict(old.detail)
    for key, value in new.detail.items():
        detail[key] = detail.get(key, 0) + value if type(value) is int else value
    if old.code == reasons.warning.TEXT_MASK_SUB_FLOOR_SPAN_HANDLED:
        return _text_mask_total(old.column, detail)
    return dataclasses.replace(old, detail=detail)


def _text_mask_total(column: str, detail: dict[str, Any]) -> Any:
    """The text_mask warning of the added counts, so its text is built from them once."""
    from decoy_engine.execution._strategies._text_mask import (
        SPANS_BY_DETECTOR_PREFIX,
        text_mask_sub_floor_warning,
    )

    notices = {
        key.removeprefix(SPANS_BY_DETECTOR_PREFIX): count
        for key, count in detail.items()
        if key.startswith(SPANS_BY_DETECTOR_PREFIX)
    }
    return text_mask_sub_floor_warning(notices, policy=detail["policy"], column=column)


def fold_warnings(seen: list[Any], result: Any, checked: dict[str, int]) -> None:
    """Add one chunk's warnings of one table to `seen`, which keeps first-emission order, and its
    checked values to `checked`.

    An equal warning is kept once (equality, because a detail is unhashable); a counting one
    (`CHUNK_COUNTED_WARNING_CODES`) adds its counts to the column's first."""
    metrics = getattr(result, "quality_metrics", {})  # a caller may hand over warnings alone
    for column, values in metrics.get(CHECKED_VALUES_METRIC, {}).items():
        checked[column] = checked.get(column, 0) + values
    for warning in result.warnings:
        if warning.code in CHUNK_COUNTED_WARNING_CODES:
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


def with_checked_totals(warnings: list[Any], checked: dict[str, int]) -> tuple[Any, ...]:
    """`warnings` with each share warning's total taken over every chunk of its column."""
    return tuple(
        dataclasses.replace(w, detail={**w.detail, "total_values": checked[w.column]})
        if "total_values" in w.detail and w.column in checked
        else w
        for w in warnings
    )


def aggregate_chunk_warnings(chunk_results: list[Any]) -> tuple[Any, ...]:
    """Order-stable union of per-chunk QualityWarnings (`fold_warnings`).

    The same warning re-emitted by every chunk (they all run the same
    plan) collapses to one, and a counting warning adds up, so the report is
    the full-frame run's; distinct warnings keep first-emission order.
    Equality-based dedup because QualityWarning carries a dict detail
    (unhashable); warning counts are tiny, so O(n^2) is irrelevant.
    """
    seen: list[Any] = []
    checked: dict[str, int] = {}
    for result in chunk_results:
        fold_warnings(seen, result, checked)
    return with_checked_totals(seen, checked)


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
