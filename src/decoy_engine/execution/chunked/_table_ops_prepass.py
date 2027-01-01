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
import pyarrow.compute as pc

from decoy_engine._arrow_types import TextWidthState, is_text
from decoy_engine._pandas_meta._columns import stored_index_fields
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
)
from decoy_engine.execution.native._faker_deterministic_admission import metadata_shape_admits
from decoy_engine.expressions import columns_read
from decoy_engine.io.source_dates import check_source_dates
from decoy_engine.providers_v2 import ProviderRegistry

__all__ = ["Declined", "TableOpsPrepass", "prepass_table_ops"]

Declined = Literal[
    "no_transforms",
    "sort",
    "dedupe_all_columns",
    "expression_columns_unknown",
    "source_footer",
    "column_type",
    "no_columns_left",
]


@dataclass(frozen=True)
class TableOpsPrepass:
    """What the ops leave. `declined` says why the job keeps the whole-table route; then nothing
    was read and the rest is None."""

    positions: pa.Array | None = None  # source positions of the rows kept, in output order
    derived: pa.Table | None = None  # the derived columns that survive, one row per position
    schema: pa.Schema | None = None  # every surviving column, in output order, without metadata
    null_counts: Mapping[str, int] | None = None  # of the kept rows, per column of `schema`
    source_rows: int | None = None
    declined: Declined | None = None


def _footer_converts(schema: pa.Schema) -> bool:
    """Whether a pandas footer asks for anything but the file's own types. pandas reads the whole
    footer, and this route reads only some columns and writes none of it, so the lane takes a
    footer only by the rule the native faker route admits one with."""
    if b"pandas" not in (schema.metadata or {}):
        return False
    first = schema.field(0)
    return not metadata_shape_admits(
        schema, column=first.name, ordinal=0, target_types=frozenset({first.type})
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
    bindings = final_bindings([n for n in schema.names if n not in index], ops)
    if not bindings:
        return TableOpsPrepass(declined="no_columns_left")

    if _footer_converts(schema):
        return TableOpsPrepass(declined="source_footer")
    # A column no op names is not converted here: the lane treats it as it does in the same job
    # without transforms.
    kept = [f.name for f in schema if f.name in named]

    carried = [name for name, origin in bindings if origin != DERIVED_ORIGIN]
    valid: dict[str, list[pa.Array]] = {name: [] for name in carried}
    pieces = [schema.empty_table().select(kept)]
    rows = 0
    judged = False
    for batch in batches:
        if date_read is not None:
            check_source_dates(batch, table=table_name, date_read=date_read)
            judged = True
        for name, masks in valid.items():
            masks.extend(batch.column(name).is_valid().chunks)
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
    made = final_bindings(narrow.column_names, ops)
    derived = result.select([n for n, origin in made if origin == DERIVED_ORIGIN])
    fields = [
        schema.field(name) if name in valid else pa.field(name, derived.column(name).type)
        for name, _ in bindings
    ]
    nulls = {
        name: len(positions[0]) - _true_at(masks, positions[0]) for name, masks in valid.items()
    }
    nulls |= {name: derived.column(name).null_count for name in derived.column_names}
    # The whole-table assembler writes text at `TextWidthState`'s width; the lane keeps the
    # source's. A job with a column the two would type differently keeps the assembler.
    width = TextWidthState().arrow_type
    if any(is_text(f.type) and f.type != width for f in fields):
        return TableOpsPrepass(declined="column_type")
    return TableOpsPrepass(positions[0], derived, pa.schema(fields), nulls, rows)


def _true_at(masks: list[pa.Array], positions: pa.Array) -> int:
    held = pa.chunked_array(masks, pa.bool_()).take(positions)
    return int(pc.sum(held).as_py() or 0)
