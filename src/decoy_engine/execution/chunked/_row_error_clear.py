"""Null the cells a chunk's row errors name.

A cell that raised a row error still holds its source value in the chunk's output table. The
chunked routes hand the failing chunk's result to the caller's `chunk_result_sink` before the
iterator raises, so every route clears those cells with this one rule first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._row_errors import RowErrorRecord


def failed_positions(records: Iterable[RowErrorRecord], *, table: str) -> dict[str, list[int]]:
    """The chunk-local row positions each column failed at, for one table's records."""
    positions: dict[str, list[int]] = {}
    for record in records:
        if record.table == table:
            positions.setdefault(record.column, []).append(record.row_index)
    return positions


def _zero(kind: pa.DataType) -> pa.Scalar[Any]:
    """A typed zero value for `kind`, or a refusal for a type whose value bytes cannot be reset."""
    if pa.types.is_boolean(kind):
        return pa.scalar(False, kind)
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return pa.scalar("", kind)
    if pa.types.is_binary(kind) or pa.types.is_large_binary(kind):
        return pa.scalar(b"", kind)
    for width in (pa.int64(), pa.int32()):
        try:
            return pa.scalar(0, width).cast(kind)
        except (pa.ArrowException, ValueError):
            continue
    raise ExecutionError(
        code=reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE,
        message=reasons.get("runtime", reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE).summary,
    )


def _nulled(column: pa.ChunkedArray, failed: pa.Array, field: pa.Field) -> pa.ChunkedArray:
    """`column` with the `failed` cells null and their value bytes zero, whatever the type.

    A null slot keeps its old bytes in the value buffer, and a pickle or IPC copy carries them;
    writing a typed zero first leaves nothing of the cell behind."""
    zeroed = pc.if_else(failed, _zero(field.type), column)  # type: ignore[attr-defined, unused-ignore]
    return pc.if_else(failed, pa.scalar(None, field.type), zeroed)  # type: ignore[attr-defined, unused-ignore]


def clear_failed_cells(table: pa.Table, positions: Mapping[str, Iterable[int]]) -> pa.Table:
    """`table` with each listed cell set to null and their value bytes zeroed. A
    column the table lacks is skipped."""
    for column, rows in positions.items():
        index = table.schema.get_field_index(column)
        bad = set(rows)
        if index < 0 or not bad:
            continue
        failed = pa.array([i in bad for i in range(table.num_rows)], pa.bool_())
        field = table.schema.field(index)
        cleared = _nulled(table.column(index), failed, field)
        table = table.set_column(index, field.with_nullable(True), cleared)
    return table
