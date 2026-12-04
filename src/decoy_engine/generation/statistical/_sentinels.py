"""Declared sentinel dates in a fitted datetime column (DATE-RANGE-SENTINEL S7, Q3).

A fit told which calendar dates are sentinels (`9999-12-31`) records their exact counts and keeps
them out of the ordinary range and bins (`contracts/distribution_sentinels.py`). A generation
column states the same dates in `preserve_values`. This module checks the two agree and turns the
recorded counts into one draw rule that both fitted date generators share:

- a non-null cell is a sentinel with probability ``count / non_null_count`` for each declared day;
- every other cell comes from the ordinary sampler, which never lands on a declared day, so a
  day's observed rate is not raised by a second path.

Every refusal is value-free: it names the column and the rule, never a date or a count.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, NoReturn

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    Refusal,
    config_position,
    config_refusal,
)
from decoy_engine._error_base import raise_bare
from decoy_engine.contracts.distribution_sentinels import (
    SENTINELS_KEY,
    SentinelCount,
    decode_pinned_sentinels,
    decode_sentinels,
    parse_declared_days,
)

# Redraws of the ordinary sampler before it falls back to the ordinary minimum. A declared day is
# one day of the sampled range, so this only runs out on a range that is that one day.
MAX_REDRAWS = 64

_NOT_COVERED = (
    "preserve_values must name exactly the dates the snapshot recorded under stats.sentinels. "
    "Refit with preserve_values_by_column when a date is not covered"
)
_BAD_BLOCK = "The snapshot's stats.sentinels block is malformed or inconsistent with its counts"
_BAD_DECLARATION = "preserve_values must list ISO dates (YYYY-MM-DD)"
_BARE_BLOCK = (
    "A snapshot with a stats.sentinels block needs the whole fit document "
    "(snapshot_document), the source column and preserve_values"
)
_BARE_DECLARATION = (
    "preserve_values needs the whole fit document (snapshot_document) from a refit "
    "with preserve_values_by_column"
)
_DATETIME_ONLY = "snapshot_document holds a datetime column only"


def _raise(refusal: Refusal) -> NoReturn:
    from decoy_engine.generation.statistical._spec import StatisticalSpecError

    raise_bare(
        StatisticalSpecError(
            code=reasons.plan.STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH, message=refusal.text
        )
    )


def _refuse_block(at: ConfigPosition) -> NoReturn:
    _raise(config_refusal(at, Problem.NOT_ALLOWED, hint=_BAD_BLOCK))


def _refuse_declaration(at: ConfigPosition) -> NoReturn:
    _raise(config_refusal(at, Problem.NOT_ALLOWED, hint=_BAD_DECLARATION))


def _refuse_not_covered(at: ConfigPosition) -> NoReturn:
    _raise(config_refusal(at, Problem.NOT_ALLOWED, hint=_NOT_COVERED))


def load_sentinels(
    declared_raw: Any,
    snapshot: Mapping[str, Any],
    col_entry: Mapping[str, Any],
    col_stats: Mapping[str, Any],
    *,
    kind: Any,
    name: Any,
) -> tuple[tuple[SentinelCount, ...], int] | None:
    """The recorded sentinel counts and the column's non-null count, or None for no block.

    The block is checked first, then the column's `preserve_values` (`declared_raw`) must name
    exactly the recorded days. A snapshot with no block and no declaration is the ordinary case and returns None.
    """
    at = config_position("statistical", Name(name), "preserve_values")
    declared: tuple[date, ...] = ()
    if declared_raw is not None and declared_raw != []:
        try:
            declared = parse_declared_days(declared_raw)
        except ValueError:
            _refuse_declaration(at)
    recorded: tuple[SentinelCount, ...] | None = None
    if SENTINELS_KEY in col_stats and kind not in ("datetime", "empty"):
        _refuse_block(at)
    if SENTINELS_KEY in col_stats:
        try:
            recorded = decode_sentinels(
                snapshot.get("schema_version"),
                col_stats,
                non_null_count=col_entry.get("non_null_count"),
            )
        except ValueError:
            recorded = None
        if recorded is None:
            _refuse_block(at)
    if tuple(c.day for c in recorded or ()) != declared:
        _refuse_not_covered(at)
    return (recorded, int(col_entry["non_null_count"])) if recorded else None


def restore_sentinels(
    stats: Mapping[str, Any], non_null_count: Any, buckets: Sequence[Any] | None, column: Any
) -> tuple[SentinelCount, ...] | None:
    """The block of a pinned spec, checked again against its own counts and buckets."""
    if SENTINELS_KEY not in stats:
        return None
    try:
        return decode_pinned_sentinels(stats, non_null_count=non_null_count, buckets=buckets or ())
    except ValueError:
        _refuse_block(config_position("statistical", Name(column)))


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


def refuse_bare_block(name: str) -> NoReturn:
    """The bare `snapshot` entry of the `distribution` strategy cannot hold a sentinel block."""
    _raise(
        config_refusal(
            config_position("statistical", Name(name)), Problem.NOT_ALLOWED, hint=_BARE_BLOCK
        )
    )


def refuse_not_datetime(name: str) -> NoReturn:
    """`snapshot_document` of the `distribution` strategy holds a datetime column only."""
    from decoy_engine.generation.statistical._spec import StatisticalSpecError

    refusal = config_refusal(
        config_position("statistical", Name(name)), Problem.NOT_ALLOWED, hint=_DATETIME_ONLY
    )
    raise_bare(
        StatisticalSpecError(code=reasons.plan.STATISTICAL_KIND_UNSUPPORTED, message=refusal.text)
    )


def refuse_bare_declaration(name: str) -> NoReturn:
    """A bare v1 `snapshot` entry has no recorded sentinels, so a declaration cannot be honored."""
    _raise(
        config_refusal(
            config_position("statistical", Name(name)), Problem.NOT_ALLOWED, hint=_BARE_DECLARATION
        )
    )


def first_open_day(low: date, high: date, declared: frozenset[date]) -> date | None:
    """The first day from `low` to `high` that is not declared, or None when all of them are."""
    day = low
    for _ in range(len(declared) + 1):
        if day > high:
            return None
        if day not in declared:
            return day
        day += timedelta(days=1)
    return None
