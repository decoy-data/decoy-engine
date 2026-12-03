"""Sentinel handling for ``windowed_date`` anchors (DATE-RANGE-SENTINEL S3, Q2).

A row whose anchor is a declared ``preserve_values`` date gets that date as its derived cell. It
is taken out before the parse, the range check and the offset draw, so a far anchor cannot fail
the batch and the derived column's own source value is never read. The other rows keep their
global row numbers, so each draws what it would without the sentinel rows.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Problem, config_position, config_refusal
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.plan._errors import refusal_error
from decoy_engine.transforms.date_preserve import PRESERVE_KEY, preserve_config_problem


def cell_day(raw: Any) -> _dt.date | None:
    """The calendar day of one anchor cell, or None when it is null or not a readable date.

    Reads the text grammar the anchor accepts, a ``date`` or a naive ``datetime``. It never uses
    pandas, so a far day (9999-12-31) is read as it is. A zoned or malformed cell is not
    matched here and goes on to the usual anchor checks.
    """
    from decoy_engine.transforms.windowed_date import (
        _ISO_ANCHOR,
        _is_null_cell,
        _names_a_real_instant,
    )

    if _is_null_cell(raw):
        return None
    if isinstance(raw, str):
        # The same calendar and clock check the anchor gets later: a malformed clock on a
        # declared day is not a sentinel, it falls through to the anchor_invalid refusal.
        if _ISO_ANCHOR.match(raw) is None or not _names_a_real_instant(raw):
            return None
        try:
            return _dt.date.fromisoformat(raw[:10])
        except ValueError:
            return None
    if isinstance(raw, _dt.datetime):
        return None if raw.tzinfo is not None else raw.date()
    if isinstance(raw, _dt.date):
        return raw
    return None


def preserve_sentinels(cfg: Mapping[str, Any]) -> tuple[_dt.date, ...]:
    """The declared ``preserve_values`` dates of a windowed_date config, sorted, or a refusal.

    The literals use the same grammar as ``date_shift``. The refusal text is fixed and holds no
    value.
    """
    problem = preserve_config_problem({PRESERVE_KEY: cfg.get(PRESERVE_KEY)}, ColumnShape.UNKNOWN)
    if problem is not None:
        raise refusal_error(
            reasons.plan.DATE_SHIFT_PRESERVE_VALUES_INVALID,
            config_refusal(
                config_position("provider_config", "preserve_values"),
                Problem.NOT_ALLOWED,
                hint="preserve_values must list ISO dates (YYYY-MM-DD), such as 9999-12-31.",
            ),
        )
    return tuple(sorted({_dt.date.fromisoformat(e) for e in cfg.get(PRESERVE_KEY) or ()}))


class SentinelSplit:
    """One batch split into the rows to derive and the rows on a declared anchor date.

    A sentinel row is written as its own anchor date and never reaches the parse, the range
    check or the offset draw, so a far anchor cannot fail the batch and the derived column's
    source value is never read. ``rest`` and ``numbers`` are the other rows and their global row
    numbers, so each draws what it would in a run where the sentinel rows are ordinary dates.
    """

    def __init__(
        self,
        cells: Sequence[Any],
        declared: AbstractSet[_dt.date],
        row_offset: int,
        positions: Sequence[int] | None,
    ) -> None:
        self._days = [cell_day(c) for c in cells]
        self._hit = [d is not None and d in declared for d in self._days]
        numbers: Sequence[int] = (
            positions if positions is not None else range(row_offset, row_offset + len(cells))
        )
        self.rest = [i for i, h in enumerate(self._hit) if not h]
        self.numbers = [int(numbers[i]) for i in self.rest]

    def merge(
        self, computed: list[str | None], on_preserved: Callable[[int], None] | None
    ) -> list[str | None]:
        """The batch's cells: ``computed`` for the rest rows, the anchor's own date elsewhere."""
        kept = len(self._hit) - len(self.rest)
        if on_preserved is not None and kept:
            on_preserved(kept)
        result: list[str | None] = [None] * len(self._hit)
        for i, value in zip(self.rest, computed, strict=True):
            result[i] = value
        for i, is_sentinel in enumerate(self._hit):
            day = self._days[i]
            if is_sentinel and day is not None:
                result[i] = day.isoformat()
        return result
