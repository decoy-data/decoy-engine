"""`IntRange`: an integer range as a keyed draw set, answered without building its slots."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import cached_property

import numpy as np
import pandas as pd

from decoy_engine.generation.pool._own_runs import (
    Analysis,
    Ints,
    Runs,
    merged,
    object_series,
    per_pair,
)
from decoy_engine.internal.own_value import SMALL_DOMAIN_MAX, canonical_key, own_value_rows

__all__ = ["IntRange", "float_of"]

_CLASS_CAP = SMALL_DOMAIN_MAX + 1
_COUNT_MAX = 2**56
_INT64_MIN, _INT64_MAX = -(2**63), 2**63 - 1


def float_of(cell: object) -> float | None:
    """The validator's float of a cell, or None when it has none or it is NaN."""
    try:
        number = float(cell)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return None if number != number else number


def _exact_int(cell: object) -> int | None:
    """The integer a cell reads as exactly, or None."""
    if isinstance(cell, (bool, np.bool_, int, np.integer)):
        return int(cell)
    if isinstance(cell, np.floating):
        cell = float(cell)
    try:
        if isinstance(cell, (bytes, bytearray, memoryview)):
            cell = bytes(cell).decode("utf-8")
        number = Decimal(cell)  # type: ignore[arg-type]
        if not number.is_finite() or number.adjusted() > 40:
            return None
        return int(number) if number == number.to_integral_value() else None
    except (TypeError, ValueError, InvalidOperation, UnicodeDecodeError):
        return None


@dataclass(frozen=True, eq=False)
class IntRange:
    """The range `lo, lo + step, ...` of `count` integers. Slot `i` holds `lo + i * step`.

    `step` is positive and `count` at most 2**56 (the argument contract). No slot is built: every
    question is answered by exact integer arithmetic or by bisection over the monotone slot
    floats."""

    lo: int
    step: int
    count: int

    def __post_init__(self) -> None:
        ints = all(type(x) is int for x in (self.lo, self.step, self.count))
        top = self.lo + (self.count - 1) * self.step if ints else 0
        if not (
            ints
            and self.step > 0
            and 0 < self.count <= _COUNT_MAX
            and self.lo >= _INT64_MIN
            and top <= _INT64_MAX
        ):
            raise ValueError("IntRange: step, count or bounds are outside the argument contract")

    @property
    def size(self) -> int:
        return self.count

    def _float_at(self, i: int) -> float:
        return float(self.lo + i * self.step)

    def _bounds(self, number: float) -> tuple[int, int]:
        """The half-open slot interval whose float equals `number`. Ties at either end included."""
        slots = range(self.count)
        return (
            bisect_left(slots, number, key=self._float_at),
            bisect_right(slots, number, key=self._float_at),
        )

    @cached_property
    def classes(self) -> tuple[tuple[int, int], ...]:
        """The `[start, stop)` slot interval of each float key, in order, at most `_CLASS_CAP`."""
        found: list[tuple[int, int]] = []
        start = 0
        while start < self.count and len(found) < _CLASS_CAP:
            stop = self._bounds(self._float_at(start))[1]
            found.append((start, stop))
            start = stop
        return tuple(found)

    @property
    def distinct(self) -> int:
        return len(self.classes)

    @property
    def small(self) -> bool:
        return self.distinct <= SMALL_DOMAIN_MAX

    def slot_of(self, number: int) -> int:
        """The slot that holds the integer, or -1."""
        top = self.lo + (self.count - 1) * self.step
        if number < self.lo or number > top or (number - self.lo) % self.step:
            return -1
        return (number - self.lo) // self.step

    def take(self, slots: Ints) -> pd.Series:
        """The values of `slots`: the one way output values are built.

        The constructor kept `lo` and the top value inside int64. A range wider than half of
        int64 can still overflow `slots * step`, so it is built from Python integers."""
        at = np.asarray(slots, dtype=np.int64)
        if (self.count - 1) * self.step <= _INT64_MAX:
            return pd.Series(self.lo + at * self.step)
        exact = [self.lo + i * self.step for i in at.tolist()]
        return pd.Series(np.array(exact, dtype=np.int64))

    def analyze(self, cells: list[object]) -> Analysis:
        return _RangeAnalysis(self, cells)


class _RangeAnalysis:
    def __init__(self, values: IntRange, cells: list[object]) -> None:
        self.values = values
        self.cells = cells
        self.cache: dict[int, Runs] = {}
        if values.small:
            self._small_arrays()

    def _candidates(self, ids: list[int]) -> dict[int, int]:
        """For each id whose cell reads as an integer in range that the pair rules call equal to
        its slot: that slot."""
        slots: dict[int, int] = {}
        for i in ids:
            number = _exact_int(self.cells[i])
            slot = -1 if number is None else self.values.slot_of(number)
            if slot >= 0:
                slots[i] = slot
        if not slots:
            return {}
        order = list(slots)
        src = object_series([self.cells[i] for i in order])
        out = object_series([self.values.lo + slots[i] * self.values.step for i in order])
        same = own_value_rows(src, out)
        return {i: slots[i] for i, ok in zip(order, same, strict=True) if ok}

    def _small_arrays(self) -> None:
        values = self.values
        n = len(self.cells)
        floats = np.array([self.values._float_at(a) for a, _ in values.classes], dtype=np.float64)
        begin = np.array([a for a, _ in values.classes], dtype=np.int64)
        end = np.array([b for _, b in values.classes], dtype=np.int64)

        def interval(numbers: list[float | None]) -> tuple[Ints, Ints]:
            a = np.zeros(n, dtype=np.int64)
            b = np.zeros(n, dtype=np.int64)
            for i, number in enumerate(numbers):
                if number is None:
                    continue
                at = int(np.searchsorted(floats, number))
                if at < floats.size and floats[at] == number:
                    a[i], b[i] = begin[at], end[at]
            return a, b

        keys = [canonical_key(c) for c in self.cells]
        self.auth_a, self.auth_b = interval([float_of(c) for c in self.cells])
        self.key_a, self.key_b = interval([k if isinstance(k, float) else None for k in keys])
        pick = self._candidates(list(range(n)))
        self.cand = np.full(n, -1, dtype=np.int64)
        for i, slot in pick.items():
            self.cand[i] = slot

    def agrees(self) -> bool:
        a, b, c = self.auth_a, self.auth_b, self.cand
        empty_auth, empty_key = a >= b, self.key_a >= self.key_b
        same = (empty_auth & empty_key) | (~empty_auth & (a == self.key_a) & (b == self.key_b))
        inside = (c < 0) | (~empty_auth & (c >= a) & (c < b))
        lone = empty_auth & (c >= 0) & (self.key_a == c) & (self.key_b == c + 1)
        return bool(np.all((same & inside) | lone))

    def matches(self) -> Ints:
        return (self.auth_a < self.auth_b) | (self.cand >= 0)

    def own_first(self, codes: Ints, first: Ints) -> Ints:
        if self.values.small:
            a, b, c = self.auth_a[codes], self.auth_b[codes], self.cand[codes]
            return ((first >= a) & (first < b)) | (first == c)
        cells = object_series(self.cells)
        return per_pair(
            codes,
            first,
            lambda c, f: own_value_rows(cells.iloc[c].reset_index(drop=True), self.values.take(f)),
        )

    def excluded(self, code: int) -> Runs:
        found = self.cache.get(code)
        if found is not None:
            return found
        if self.values.small:
            a, b, c = int(self.auth_a[code]), int(self.auth_b[code]), int(self.cand[code])
            slot = c
        else:
            number = float_of(self.cells[code])
            a, b = (0, 0) if number is None else self.values._bounds(number)
            slot = self._candidates([code]).get(code, -1)
        parts = [Runs(np.array([a]), np.array([b]))] if a < b else []
        if slot >= 0:
            parts.append(Runs(np.array([slot]), np.array([slot + 1])))
        found = self.cache[code] = merged(parts)
        return found
