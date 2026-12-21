"""Null the cells a chunk's row errors name.

A cell that raised a row error still holds its source value in the chunk's output table. The
chunked routes hand the failing chunk's result to the caller's `chunk_result_sink` before the
iterator raises, so every route clears those cells with this one rule first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.execution._row_errors import RowErrorRecord


def failed_positions(records: Iterable[RowErrorRecord], *, table: str) -> dict[str, list[int]]:
    """The chunk-local row positions each column failed at, for one table's records."""
    positions: dict[str, list[int]] = {}
    for record in records:
        if record.table == table:
            positions.setdefault(record.column, []).append(record.row_index)
    return positions


def clear_failed_cells(table: pa.Table, positions: Mapping[str, Iterable[int]]) -> pa.Table:
    """`table` with each listed cell set to null, its bytes included for an integer column. A
    column the table lacks is skipped."""
    for column, rows in positions.items():
        index = table.schema.get_field_index(column)
        bad = set(rows)
        if index < 0 or not bad:
            continue
        failed = pa.array([i in bad for i in range(table.num_rows)], pa.bool_())
        field = table.schema.field(index)
        cleared = pc.if_else(  # type: ignore[attr-defined, unused-ignore]
            failed, pa.scalar(None, field.type), table.column(index)
        )
        if pa.types.is_integer(field.type):
            # A null slot keeps its old bytes in the value buffer, and a pickle or IPC copy carries
            # them; rebuilding writes zeros there.
            cleared = pa.chunked_array([pa.array(cleared.to_pylist(), field.type)])
        table = table.set_column(index, field.with_nullable(True), cleared)
    return table
