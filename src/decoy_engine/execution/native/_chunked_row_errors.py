"""Row errors for the native chunked route.

The oracle chunked leg drains each handler's `RowError`s into table-attributed
`RowErrorRecord`s in work-list order (`_runner.order_work`: topological, with a sorted
tie-break) and fails closed on the first chunk that has any. The native chunk loop visits
columns in source-schema order, so its collected errors are re-sorted here into the
oracle's order. A native-admitted table has no FK edges (`fk_relationship_not_native_route`)
and only scalar nodes, so the work-list order is the sorted column name.

`row_index` is relative to the chunk. The oracle chunked leg never adds the chunk's global
offset (`_row_errors.row_error_records`), so adding it here would make the legs disagree.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pyarrow as pa

from decoy_engine.execution._row_errors import (
    RowErrorRecord,
    repair_all_missing_types,
    row_error_records,
)
from decoy_engine.execution.chunked import clear_failed_cells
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
        for record in row_error_records(
            format_error_row_errors(column, attributed[column][1], attributed[column][0]), table
        )
    )


def null_failed(
    table: pa.Table,
    attributed: Mapping[str, AttributedPositions],
    seeds: Mapping[str, Any],
    source: pa.Schema,
) -> pa.Table:
    """`table` with each failed cell null, by the shared rule in `chunked._row_error_clear`.

    A column whose every cell is now null keeps the output type its strategy declares, through
    the helper the output assembler uses on the oracle leg, so the two legs hand the sink one type.
    The source type is the input chunk's (`source`), as the assembler reads the source table's."""
    out = clear_failed_cells(table, {c: pos for c, (_op, pos) in attributed.items()})
    strategies = {
        column: (seed.strategy, seed.provider_config)
        for column in attributed
        if (seed := seeds.get(column)) is not None
    }
    return repair_all_missing_types(out, strategies, source)[0]
