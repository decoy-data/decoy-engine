"""Lines of a fixed-width file that differ in length from its first line, told once per table.

The one parser (`_fixed_width_reader`) counts them while it reads. A read that reaches the end of
the file records the count under the table name in the scope of the run, so a whole read, a lazy
read and a count pass of the same file leave the same entry and a run warns once. A read that
stops early (a sample) records nothing, because its numbers would differ. Outside a scope nothing
is recorded.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True)
class LineSpread:
    """How many lines differ in length from the first line, and the number of the first one."""

    rows: int
    first_line: int


_SEEN: ContextVar[dict[str, LineSpread] | None] = ContextVar("fixed_width_spread", default=None)


@contextlib.contextmanager
def spread_scope() -> Iterator[dict[str, LineSpread]]:
    """The spreads that complete reads record inside the block, by table name."""
    seen: dict[str, LineSpread] = {}
    token = _SEEN.set(seen)
    try:
        yield seen
    finally:
        _SEEN.reset(token)


def recorded_spreads() -> dict[str, LineSpread]:
    """A copy of what the current scope holds, or nothing outside a scope."""
    return dict(_SEEN.get() or {})


def note_spread(table: str | None, spread: LineSpread | None) -> None:
    """Record `spread` for `table`; an equal read of the same file overwrites with equal numbers."""
    seen = _SEEN.get()
    if seen is not None and table is not None and spread is not None:
        seen[table] = spread
