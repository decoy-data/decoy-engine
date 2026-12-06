"""Row errors for the native chunked route.

The oracle chunked leg drains each handler's `RowError`s into table-attributed
`RowErrorRecord`s in work-list order (`_runner.order_work`: topological, with a sorted
tie-break) and fails closed on the first chunk that has any. The native chunk loop visits
columns in source-schema order, so its collected errors are re-sorted here into the
oracle's order. A native-admitted table has no FK edges (`fk_relationship_not_native_route`)
and only scalar nodes, so the work-list order is the sorted column name.

`row_index` is relative to the chunk. The oracle chunked leg never adds the chunk's global
offset (`_row_errors.drain_row_errors`), so adding it here would make the legs disagree.
"""

from __future__ import annotations

from collections.abc import Mapping

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.execution._row_errors import RowErrorRecord, drain_row_errors
from decoy_engine.execution.native._date_shift_ext import format_error_row_errors

# One column's row errors: the operator that produced them and the chunk-local positions. The
# operator picks the reason text, so no caller keeps a side set of "columns of operator X".
AttributedPositions = tuple[str, tuple[int, ...]]


def format_error_records(
    table: str, attributed: Mapping[str, AttributedPositions]
) -> tuple[RowErrorRecord, ...]:
    """One `format_error` record per chunk-local position, columns in oracle work order."""
    return tuple(
        record
        for column in sorted(attributed)
        for record in drain_row_errors(
            format_error_row_errors(column, attributed[column][1], attributed[column][0]),
            table=table,
        )
    )


def clear_failed(masked: pa.Table, attributed: Mapping[str, AttributedPositions]) -> pa.Table:
    """`masked` with each failed cell set to null.

    A cell that raised a row error keeps its source text in the masked chunk. The failing chunk
    reaches the caller's sink before the iterator raises, so those cells must not travel with it.
    Every other cell is already masked, or is a column the plan never touches."""
    for column, (_operator, positions) in attributed.items():
        index = masked.schema.get_field_index(column)
        if index < 0 or not positions:
            continue
        bad = set(positions)
        failed = pa.array([i in bad for i in range(masked.num_rows)], pa.bool_())
        field = masked.schema.field(index)
        cleared = pc.if_else(  # type: ignore[attr-defined, unused-ignore]
            failed, pa.scalar(None, field.type), masked.column(index)
        )
        masked = masked.set_column(index, field.with_nullable(True), cleared)
    return masked
