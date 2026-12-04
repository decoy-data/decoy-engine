"""Putting the two halves of a mixed table back together.

`assemble_mixed` builds the output through the one assembler, taking each native target from the
native half and each Python target from the Python half. `merge_half_warnings` gives one warning
list in the oracle's work order.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pyarrow as pa

from decoy_engine.execution._chunked_carry import untouched_columns
from decoy_engine.execution.pipeline._column_partition import ColumnPartition
from decoy_engine.execution.pipeline._source_types import (
    empty_frame_for,
    table_from_pandas_keeping_source_types,
)
from decoy_engine.execution.work_order.exact_outputs import ExactColumn

PROJECTION_SOURCE = "output_projection"


def _native_field(batch: pa.Table, native_out: pa.Table, name: str) -> pa.Field:
    """The field for a native target. The source field is kept when the native type equals it
    (so field metadata survives); a native op that changes the type (a hash of an int64 is a
    string) keeps its own field, or the assembler would drop the entry as a type mismatch."""
    out_field = native_out.schema.field(name)
    if name in batch.schema.names and batch.schema.field(name).type.equals(out_field.type):
        return batch.schema.field(name)
    return out_field


def assemble_mixed(
    batch: pa.Table,
    partition: ColumnPartition,
    native_out: pa.Table,
    python_out: pa.Table,
    *,
    registry: Any,
) -> pa.Table:
    """One output table for `batch`: native targets from `native_out`, Python targets (and the
    columns the Python half created) from `python_out`, every other column as the batch holds it.

    A target that neither half supplies raises `OUTPUT_ASSEMBLY_COLUMNS_MISMATCH` in the
    assembler, so a column the partition forgot never leaves as its raw source value."""
    native = {
        c: ExactColumn(_native_field(batch, native_out, c), native_out.column(c))
        for c in native_out.column_names
        if c in partition.native_targets
    }
    python_cols = [c for c in python_out.column_names if c in partition.python_targets]
    untouched = untouched_columns(
        [*partition.native, *partition.python],
        batch.column_names,
        registry,
        (),
        partition.table,
    )
    return table_from_pandas_keeping_source_types(
        empty_frame_for(batch),
        batch,
        untouched,
        arrow_columns=native,
        python_half=python_out.select(python_cols),
    )


def merge_half_warnings(
    native: Sequence[Any], python: Sequence[Any], rank: Mapping[str, int]
) -> tuple[Any, ...]:
    """The warnings of both halves in work order, projection warnings last.

    `rank` maps a column to its node's position in the oracle's work order. Each half's list is
    already in its own order, which is a subsequence of the full order, so a stable sort by rank
    gives the oracle's list. The Python half's own projection warnings are dropped: the native
    half checks the whole chunk against the full plan."""
    projection = [w for w in native if getattr(w, "provider", None) == PROJECTION_SOURCE]
    kept = [w for w in (*native, *python) if getattr(w, "provider", None) != PROJECTION_SOURCE]
    kept.sort(key=lambda w: rank.get(getattr(w, "column", None) or "", len(rank)))
    return (*kept, *projection)


__all__ = ["assemble_mixed", "merge_half_warnings"]
