"""Row indices after declared quarantine removed some rows: row errors and failed cells follow them."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any


def _new_positions(kept: Mapping[str, list[int]]) -> dict[str, dict[int, int]]:
    """Per table, each kept row's old index to its new one."""
    return {t: {old: new for new, old in enumerate(rows)} for t, rows in kept.items()}


def remap_row_errors(records: Any, kept: Mapping[str, list[int]]) -> tuple[Any, ...]:
    """Row errors keep pointing at the same rows after declared quarantine removed some.

    ``kept[table]`` lists the old index of every row of that table that remains; a table absent
    from ``kept`` lost no rows. Order is preserved.
    """
    if not kept:
        return tuple(records)
    index = _new_positions(kept)
    out = []
    for rec in records:
        table_index = index.get(rec.table)
        if table_index is None:
            out.append(rec)
        elif rec.row_index in table_index:
            out.append(dataclasses.replace(rec, row_index=table_index[rec.row_index]))
    return tuple(out)


def remap_failed_cells(cells: Any, kept: Mapping[str, list[int]]) -> None:
    """The failed cells of each table in ``kept`` follow their rows, by the same map the row
    errors use. A removed row's cell is dropped; a table absent from ``kept`` is unchanged."""
    for table, new_of_old in _new_positions(kept).items():
        cells.remap(table, new_of_old)
