"""Excluded-slot arithmetic for the keyed own-value draw: runs, the rank map, shared types."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeAlias

import numpy as np
import pandas as pd

__all__ = [
    "EMPTY",
    "Analysis",
    "Ints",
    "Runs",
    "merged",
    "nth_allowed_run",
    "nth_allowed_slot",
    "object_series",
    "per_pair",
    "runs_of_slots",
]

Ints: TypeAlias = "np.ndarray[Any, Any]"


def nth_allowed_slot(index: Any, excluded: Any) -> Ints:
    """Map an index in `[0, m - e)` to the slot of that rank outside `excluded`.

    `excluded` is the sorted array of `e` distinct excluded slots of a set of `m`. With
    `T[i] = excluded[i] - i`, the slot is `index + (count of i with T[i] <= index)`, one
    `searchsorted`. The map is one-to-one onto the allowed slots and keeps their order."""
    pick = np.asarray(index, dtype=np.int64)
    gone = np.asarray(excluded, dtype=np.int64)
    if gone.size == 0:
        return pick.copy()
    shift = np.searchsorted(gone - np.arange(gone.size, dtype=np.int64), pick, side="right")
    return pick + shift


def nth_allowed_run(index: Any, starts: Any, stops: Any) -> Ints:
    """`nth_allowed_slot` for an excluded set given as sorted, disjoint, half-open runs.

    The cost is logarithmic in the number of runs and constant in the run lengths."""
    pick = np.asarray(index, dtype=np.int64)
    begin = np.asarray(starts, dtype=np.int64)
    if begin.size == 0:
        return pick.copy()
    length = np.asarray(stops, dtype=np.int64) - begin
    taken = np.cumsum(length)
    k = np.searchsorted(begin - (taken - length), pick, side="right")
    return pick + np.where(k > 0, taken[np.maximum(k - 1, 0)], 0)


@dataclass(frozen=True, eq=False)
class Runs:
    """Excluded slots as sorted, disjoint, half-open runs."""

    starts: Ints
    stops: Ints

    def count(self) -> int:
        return int(np.sum(self.stops - self.starts))

    def nth(self, index: Ints) -> Ints:
        return nth_allowed_run(index, self.starts, self.stops)

    def slots(self) -> Ints:
        if self.starts.size == 0:
            return np.empty(0, dtype=np.int64)
        return np.concatenate([np.arange(a, b, dtype=np.int64) for a, b in self._pairs()])

    def _pairs(self) -> list[tuple[int, int]]:
        return list(zip(self.starts.tolist(), self.stops.tolist(), strict=True))


EMPTY = Runs(np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64))


def runs_of_slots(slots: Ints) -> Runs:
    if slots.size == 0:
        return EMPTY
    cut = np.flatnonzero(np.diff(slots) != 1) + 1
    return Runs(slots[np.concatenate(([0], cut))], slots[np.concatenate((cut - 1, [-1]))] + 1)


def merged(parts: Sequence[Runs]) -> Runs:
    """The union of runs, overlapping and adjacent runs joined."""
    live = [p for p in parts if p.starts.size]
    if not live:
        return EMPTY
    if len(live) == 1:
        return live[0]
    begin = np.concatenate([p.starts for p in live])
    end = np.concatenate([p.stops for p in live])
    order = np.argsort(begin, kind="stable")
    begin, end = begin[order], end[order]
    reach = np.maximum.accumulate(end)
    head = np.concatenate(([True], begin[1:] > reach[:-1]))
    at = np.flatnonzero(head)
    return Runs(begin[at], np.maximum.reduceat(end, at))


def object_series(cells: Sequence[object]) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


class Analysis(Protocol):
    """What `keyed_slots` asks of a set about the distinct source cells of one batch."""

    def agrees(self) -> bool: ...
    def matches(self) -> Ints: ...
    def own_first(self, codes: Ints, first: Ints) -> Ints: ...
    def excluded(self, code: int) -> Runs: ...


def per_pair(codes: Ints, slots: Ints, decide: Callable[[Ints, Ints], Ints]) -> Ints:
    """`decide(codes, slots)` once per distinct (code, slot) pair, spread back to every row."""
    pairs, back = np.unique(np.stack([codes, slots], axis=1), axis=0, return_inverse=True)
    return np.asarray(decide(pairs[:, 0], pairs[:, 1]), dtype=bool)[np.asarray(back).reshape(-1)]
