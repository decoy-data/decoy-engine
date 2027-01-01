"""The quarantine step of one sequential table: the rows a covered row error removes."""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from decoy_engine.execution.pipeline.post_scan import note_quarantined
from decoy_engine.quarantine import compute_quarantine, quarantine_row_mask


def drop_covered_rows(
    table: str,
    out: pa.Table,
    records: tuple[Any, ...],
    quarantine: dict[str, Any] | None,
    failed_cells: Any,
    entries: list[Any],
    counts_by_trigger: dict[str, int],
) -> tuple[pa.Table, list[int]]:
    """`out` without the rows `records` (all covered by the quarantine policy) take out, and the
    positions of `out` they were. The gate is told the rows before they go, and the entries and
    the counts by trigger are added to the run's. Without records nothing is removed."""
    if not records:
        return out, []
    removed = quarantine_row_mask({table: out}, None, quarantine, row_errors=records)
    note_quarantined({table: out}, removed)
    filtered, found, counts, _total = compute_quarantine(
        {table: out}, None, quarantine, row_errors=records, failed_cells=failed_cells
    )
    entries.extend(found)
    for trigger, n in counts.items():
        counts_by_trigger[trigger] = counts_by_trigger.get(trigger, 0) + n
    return filtered[table], sorted(removed.get(table, ()))
