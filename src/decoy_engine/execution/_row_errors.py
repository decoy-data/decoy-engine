"""The per-row error channel (Sprint 2 honesty pack, S5 / D7).

Established methodology (CLAUDE.md core rule): the side-channel bad-row
pattern of Spark's `badRecordsPath` / PERMISSIVE-mode corrupt-record column
and pandas `read_csv(on_bad_lines=...)`: a malformed row is routed to a named
side channel, never silently passed through, and the default remains
fail-loud. This module is that side channel for the engine's strategy
handlers.

`RowError` is what a strategy handler appends to `StrategyContext.row_errors`
(the frozen dataclass's one mutable-sink field; append, never reassign --
trap T6). `RowErrorRecord` is what the execution adapter produces after
attributing the handler's error to its table: the adapter is the only layer
that knows which table a node belongs to, so table-attribution happens at
the drain point, not inside the handler.

`reason` NEVER embeds the cell value (trap T3): "value at row 4130 is not
numeric", never "value 'SSN 543-...' is not numeric". The quarantine JSONL
is the one designed home for raw row content; error reasons travel into
manifests and logs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa


@dataclass(frozen=True)
class RowError:
    """One per-row failure recorded by a strategy handler.

    Args:
        column: Column name the handler was masking.
        row_index: 0-based position in the table's frame.
        trigger: ``"format_error"`` (a cell could not be coerced/parsed under
            the declared strategy) or ``"mask_error"`` (a per-value masking
            operation raised).
        reason: Human-readable explanation. Never embeds the cell value.
    """

    column: str
    row_index: int
    trigger: str
    reason: str


@dataclass(frozen=True)
class RowErrorRecord:
    """A table-attributed `RowError`, as carried on `ExecutionResult.row_errors`.

    Produced by the execution adapter's drain point (`drain_row_errors`),
    which is the only layer that knows a node's table.
    """

    table: str
    column: str
    row_index: int
    trigger: str
    reason: str


def drain_row_errors(sink: list[RowError], *, table: str) -> tuple[RowErrorRecord, ...]:
    """Attribute every `RowError` in `sink` to `table`, clear `sink`, and
    return the resulting `RowErrorRecord`s.

    Called by the execution adapters after EACH node dispatch (scalar,
    composite, and FK-resolve paths all route through the same drain point),
    so no row error is ever silently dropped regardless of which node
    produced it. `sink` is `ctx.row_errors`, the shared mutable list on the
    frozen `StrategyContext`; this function mutates it in place (`.clear()`)
    rather than reassigning it (trap T6: the sink's identity is what the
    handlers hold a reference to).

    Args:
        sink: The list to drain (typically `ctx.row_errors`).
        table: Table name to attribute every drained error to.

    Returns:
        Tuple of RowErrorRecord, one per drained RowError, in order.
    """
    if not sink:
        return ()
    records = tuple(
        RowErrorRecord(
            table=table, column=e.column, row_index=e.row_index, trigger=e.trigger, reason=e.reason
        )
        for e in sink
    )
    sink.clear()
    return records


@dataclass
class TableCells:
    """The failed cells of one table, private to one run.

    `recorded` holds the positions the row errors name (candidates only). `cells` holds the exact
    one-cell Arrow array of each cell actually set aside, by row position then column."""

    recorded: dict[str, set[int]] = field(default_factory=dict)
    cells: dict[int, dict[str, pa.Array]] = field(default_factory=dict)


class FailedCells:
    """Exact failed cells of one run, by table. Never part of a public result, record or error.

    A cell a produced column cannot hold beside its neighbours (an integer beside text) is kept
    here from the point it is set aside to the quarantine entry that finally carries it."""

    def __init__(self) -> None:
        self._tables: dict[str, TableCells] = {}

    def table(self, name: str) -> TableCells:
        """The view of one table; a reader or writer of it can touch no other table."""
        return self._tables.setdefault(name, TableCells())

    def note(self, records: Iterable[RowErrorRecord]) -> None:
        """Remember the positions `records` name as candidates for set-aside."""
        for r in records:
            self.table(r.table).recorded.setdefault(r.column, set()).add(r.row_index)

    def remap(self, table: str, new_of_old: Mapping[int, int]) -> None:
        """Re-key the kept cells of `table` by `new_of_old`; a row it lacks was removed."""
        view = self._tables.get(table)
        if view is not None:
            view.cells = {new_of_old[r]: c for r, c in view.cells.items() if r in new_of_old}

    def release(self, table: str) -> None:
        self._tables.pop(table, None)

    def overlay(self, table: str, row: int) -> dict[str, Any]:
        """The exact value of each cell set aside in (`table`, `row`), by column."""
        view = self._tables.get(table)
        cells = view.cells.get(row) if view is not None else None
        return {column: array[0].as_py() for column, array in cells.items()} if cells else {}


class ResidentSources(dict[str, Any]):
    """`sources` that also carry the run's `FailedCells` into the stock pandas `run`.

    It adds no parameter to `run`, no state to the adapter and nothing to its result."""

    def __init__(self, sources: Mapping[str, Any], failed: FailedCells) -> None:
        super().__init__(sources)
        self.failed = failed


def run_resident(
    adapter: Any, failed: FailedCells, plan: Any, sources: Mapping[str, Any], **kwargs: Any
) -> Any:
    """`adapter.run(plan, sources, **kwargs)`, with the stock pandas run filling `failed`.

    An adapter that does not collect (a custom class, a test double) gets the plain `sources`,
    and `failed` stays empty."""
    if getattr(type(adapter), "collects_failed_cells", False):
        sources = ResidentSources(sources, failed)
    return adapter.run(plan, sources, **kwargs)
