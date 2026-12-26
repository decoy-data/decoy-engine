"""Which key columns a relationship can read after they are masked.

A child key is written as one unit per declared column list. A relationship whose parent key shares
a column with such a unit has to run after it, whatever the two column lists look like: another
order, a subset, another table. Two relationships can also read each other's columns (two tables
that both carry a tenant id and reference each other). No order satisfies both then, so those reads
are reported as `unordered` and stay as they are.

One owner for two readers that must agree: the work order adds the `ordered` waits, and the plan
check refuses a child that declares a mask over an `unordered` read.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

__all__ = ["KeyOrder", "key_order"]

KeyColumns = tuple[str, tuple[str, ...]]


@dataclass(frozen=True)
class KeyOrder:
    """For each child key: the child keys it waits for, and those it reads before they are final."""

    ordered: Mapping[KeyColumns, frozenset[KeyColumns]]
    unordered: Mapping[KeyColumns, frozenset[KeyColumns]]


def _reachable(start: KeyColumns, reads: Mapping[KeyColumns, set[KeyColumns]]) -> set[KeyColumns]:
    found: set[KeyColumns] = set()
    waiting = [start]
    while waiting:
        for key in reads[waiting.pop()] - found:
            found.add(key)
            waiting.append(key)
    return found


def key_order(edges: Iterable[tuple[KeyColumns, KeyColumns]]) -> KeyOrder:
    """The order between the child keys of `(parent key, child key)` pairs.

    A parent key that is exactly another child key is left out of `unordered`: that wait is the
    relationship graph's own, and a cycle of those is refused there."""
    pairs = tuple(edges)
    reads: dict[KeyColumns, set[KeyColumns]] = {child: set() for _, child in pairs}
    exact: set[tuple[KeyColumns, KeyColumns]] = set()
    for (table, columns), child in pairs:
        for written in reads:
            if written[0] == table and not set(columns).isdisjoint(written[1]):
                reads[child].add(written)
        exact.add((child, (table, columns)))
    ordered: dict[KeyColumns, frozenset[KeyColumns]] = {}
    unordered: dict[KeyColumns, frozenset[KeyColumns]] = {}
    for child, writers in reads.items():
        circular = {key for key in writers if key == child or child in _reachable(key, reads)}
        ordered[child] = frozenset(writers - circular)
        unordered[child] = frozenset(key for key in circular if (child, key) not in exact)
    return KeyOrder(ordered, unordered)
