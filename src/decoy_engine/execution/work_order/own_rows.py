"""Which rows of a row-level column the leak check should compare, recorded as a bool mask.

A handler records the rows it meant to change (a `when:` selection, a date column's usable rows).
It never counts: the leakage scan compares the delivered rows with their own source rows after
the last writer and after any row is dropped. The recorder takes a mask only from the node the
work order is dispatching now (same table, a column that node writes, the main frame's row count,
never an FK node), so a handler that runs on a scratch frame (an orphan remap, a nested leaf)
cannot write a mask of the wrong shape or for the wrong rows.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError


class OwnRowSelection:
    """The per-run eligible-row masks, keyed (table, column), and the scope that gates writes."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], np.ndarray[Any, Any]] = {}
        self._scope: tuple[str, frozenset[str], bool, int] | None = None

    def begin_node(self, op: Any, n_rows: int) -> None:
        """Open the scope of the node being dispatched; an FK node opens none."""
        if op.kind == "fk":
            self._scope = None
        else:
            self._scope = (op.table, frozenset(op.writes), bool(op.wildcard), n_rows)

    def end_node(self) -> None:
        """Close the scope; a mask whose length is not the scope's row count never leaves it."""
        scope, self._scope = self._scope, None
        if scope is None:
            return
        table, _writes, _wildcard, n_rows = scope
        if any(t == table and len(m) != n_rows for (t, _c), m in self.rows.items()):
            raise ExecutionError(
                code=reasons.runtime.HANDLER_ROW_COUNT_CHANGED,
                message=f"an eligible-row mask for table {table!r} does not match its row count.",
            )

    def record(self, column: str, positions: Any, n_rows: int) -> None:
        scope = self._scope
        if scope is None:
            return
        table, writes, wildcard, rows = scope
        if n_rows != rows or not (wildcard or column in writes):
            return
        mask = np.zeros(rows, dtype=bool)
        mask[positions] = True
        key = (table, column)
        kept = self.rows.get(key)
        self.rows[key] = mask if kept is None else kept | mask


def take_rows(
    selection: Mapping[tuple[str, str], Any], kept: Mapping[str, Sequence[int]]
) -> dict[tuple[str, str], Any]:
    """The selection with each table's masks cut to the rows a cast render kept."""
    return {
        (table, column): mask[list(kept[table])] if table in kept else mask
        for (table, column), mask in selection.items()
    }


def drop_rows(
    selection: Mapping[tuple[str, str], Any], removed: Mapping[str, set[int]]
) -> dict[tuple[str, str], Any]:
    """The selection with the rows quarantine removed cut out, as the output and source are."""
    out = dict(selection)
    for (table, column), mask in selection.items():
        bad = removed.get(table)
        if bad:
            keep = np.ones(len(mask), dtype=bool)
            keep[list(bad)] = False
            out[(table, column)] = mask[keep]
    return out
