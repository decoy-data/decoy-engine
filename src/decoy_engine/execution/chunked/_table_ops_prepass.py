"""The prepass of table transforms in chunks: run the ops once, on whole columns.

A column store's late materialization: the ops read only their own columns, and what comes out is
a selection vector (the kept source positions) and the computed columns, which a stream over the
source can splice in. The expressions never run per batch, so whole-column refusals, `x.mean()`,
declared-type views and `limit` are the whole-table code on the whole columns.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import pyarrow as pa

from decoy_engine._pandas_meta._columns import stored_index_fields
from decoy_engine._pandas_meta._descriptors import column_metadata, pairs_for
from decoy_engine._pandas_meta._effective import effective_meta
from decoy_engine.config import (
    DERIVED_ORIGIN,
    DedupeOp,
    DeriveOp,
    DropColumnOp,
    FilterOp,
    SortOp,
    TransformOp,
    final_bindings,
)
from decoy_engine.execution import _transforms
from decoy_engine.execution._transforms_table import (
    prepare_table_ops,
    run_table_ops,
    to_transform_frame,
)
from decoy_engine.expressions import columns_read
from decoy_engine.io.source_dates import check_source_dates
from decoy_engine.providers_v2 import ProviderRegistry

__all__ = ["Declined", "TableOpsPrepass", "prepass_table_ops"]

Declined = Literal[
    "no_transforms",
    "sort",
    "dedupe_all_columns",
    "expression_columns_unknown",
    "unread_column_type",
    "unread_column_footer",
    "no_columns_left",
]


@dataclass(frozen=True)
class TableOpsPrepass:
    """What the ops leave. `declined` says why the job keeps the whole-table route; then nothing
    was read and the other two are None."""

    positions: pa.Array | None = None  # source positions of the rows kept, in output order
    derived: pa.Table | None = None  # the derived columns that survive, one row per position
    declined: Declined | None = None


def _converts_for_every_value(kind: pa.DataType) -> bool:
    """Types whose pandas conversion cannot refuse, so a column no op reads can be left out."""
    return (
        pa.types.is_string(kind)
        or pa.types.is_large_string(kind)
        or pa.types.is_boolean(kind)
        or pa.types.is_integer(kind)
        or pa.types.is_float32(kind)
        or pa.types.is_float64(kind)
        or pa.types.is_timestamp(kind)
    )


def _footer_allows_leaving_out(schema: pa.Schema, omitted: list[pa.Field]) -> bool:
    """Whether converting without `omitted` is the same as converting with them. pandas reads the
    whole footer: a recorded type can refuse a value, and an entry it cannot use decides whether
    any is read. So: no footer, or a usable one with no stored index that records each omitted
    column as what it is."""
    if not omitted or b"pandas" not in (schema.metadata or {}):
        return True
    meta = effective_meta(schema)
    if meta.blob is None or meta.index_names:
        return False
    recorded = {
        c.get("field_name"): (c["pandas_type"], c["numpy_type"], c.get("metadata"))
        for c in meta.columns
    }
    return all(
        pairs_for(f.type)
        and recorded.get(f.name) == (*pairs_for(f.type)[0], column_metadata(f.type))
        for f in omitted
    )


def _named_columns(ops: Collection[TransformOp]) -> set[str] | Declined:
    """Every column name an op reads or writes, or why the ops need the whole table."""
    named: set[str] = set()
    for op in ops:
        if isinstance(op, SortOp):
            return "sort"
        if isinstance(op, DedupeOp):
            if op.columns is None:
                return "dedupe_all_columns"
            named |= set(op.columns)
        elif isinstance(op, DropColumnOp):
            named |= set(op.columns)
        elif isinstance(op, (FilterOp, DeriveOp)):
            read = columns_read(op.expression)
            if read is None:
                return "expression_columns_unknown"
            named |= read
            if isinstance(op, DeriveOp):
                named.add(op.column)
    return named


@_transforms.transform_boundary("prepass_table_ops")
def prepass_table_ops(
    config: Mapping[str, Any],
    table_name: str,
    schema: pa.Schema,
    batches: Iterable[pa.Table],
    *,
    date_read: Collection[str] | None,
    registry: ProviderRegistry | None = None,
) -> TableOpsPrepass:
    """Apply `table_name`'s transforms to the source that `batches` yields, keeping only the
    columns the ops name. `schema` is the source's; `batches` is read to its end.

    `date_read` is the columns a strategy reads, for the route's source-date judgement of every
    batch. None skips it, as `apply_table_transforms` does.

    Refuses what `apply_table_transforms` refuses on the whole table. Where several columns are
    bad, which one is named may differ."""
    ops = prepare_table_ops(config, table_name, schema, registry=registry)
    if not ops:
        return TableOpsPrepass(declined="no_transforms")
    named = _named_columns(ops)
    if isinstance(named, str):
        return TableOpsPrepass(declined=named)
    index = stored_index_fields(schema)
    # With no column left the whole table has no row left either, which positions cannot say.
    if not final_bindings([n for n in schema.names if n not in index], ops):
        return TableOpsPrepass(declined="no_columns_left")

    kept = [f.name for f in schema if f.name in named]
    unread = [f for f in schema if f.name not in named]
    dates = [f.name for f in unread if pa.types.is_date(f.type)]
    if any(f.name not in dates and not _converts_for_every_value(f.type) for f in unread):
        return TableOpsPrepass(declined="unread_column_type")

    if not _footer_allows_leaving_out(schema, unread):
        return TableOpsPrepass(declined="unread_column_footer")

    pieces = [schema.empty_table().select(kept)]
    rows = 0
    judged = False
    for batch in batches:
        if date_read is not None:
            check_source_dates(batch, table=table_name, date_read=date_read)
            judged = True
        for name in dates:  # no op reads it, but a value pandas cannot hold must still refuse
            to_transform_frame(batch.select([name]))
        if kept:
            pieces.append(batch.select(kept))
        rows += batch.num_rows
        del batch  # the columns left out are not held through the conversion below
    if date_read is not None and not judged:  # a time zone refuses without a single row
        check_source_dates(schema.empty_table(), table=table_name, date_read=date_read)
    # Without a column Arrow cannot add up the rows, and `limit` alone names none.
    narrow = pa.concat_tables(pieces) if kept else pa.table({"_": pa.nulls(rows)}).select([])

    positions: list[pa.Array] = []
    result = run_table_ops(config, table_name, narrow, ops, positions=positions)
    bindings = final_bindings(narrow.column_names, ops)
    derived = result.select([n for n, origin in bindings if origin == DERIVED_ORIGIN])
    return TableOpsPrepass(positions=positions[0], derived=derived)
