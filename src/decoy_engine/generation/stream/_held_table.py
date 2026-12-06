"""The held table stage: a table whose declined columns run by their whole-table function.

A table with held columns streams its admitted columns as any other table does, keeping the
batches. It then computes each held column once, by the same legacy function and over the same
`generated` mapping the whole-table route gives it, types the held values, and yields the batches
again with the held columns spliced in. So a held column costs one pass over the table, and every
other column keeps its stream.

`PrefixData` is the mapping a held function reads. It holds the columns declared before the held
column, in declared order, exactly as the legacy loop's `data` does at that turn. The resolver is
not consulted, so an option the resolver does not list cannot change a value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation._admission import admitted_types
from decoy_engine.generation._numeric_typing import (
    numeric_plan,
    provider_text_columns,
    reader_types,
)
from decoy_engine.generation._statistical_column import arrow_table
from decoy_engine.generation.stream._batches import check_width
from decoy_engine.generation.stream._whole_column import table_column_values

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from decoy_engine.generation.stream._column_plan import TableColumnPlan
    from decoy_engine.generation.stream._table_stage import StageContext

__all__ = ["PrefixData", "admitted_view", "held_batches"]


class PrefixData(dict[str, list[Any]]):
    """The `generated` mapping at a held column's turn.

    It starts with the kept columns declared before the first held column. Each time a held
    column's values are stored, the kept columns declared between it and the next held column
    are added. At every turn the keys and their order are those of the legacy loop's `data`.
    """

    def __init__(
        self,
        columns: Sequence[dict[str, Any]],
        held: frozenset[str],
        keep: dict[str, list[Any]],
    ) -> None:
        super().__init__()
        self._names = [c["name"] for c in columns]
        self._position = {n: i for i, n in enumerate(self._names)}
        self._held = held
        self._keep = keep
        self._admit_from(0)

    def _admit_from(self, start: int) -> None:
        for name in self._names[start:]:
            if name in self._held:
                return
            if name in self._keep:
                dict.__setitem__(self, name, self._keep.pop(name))

    def __setitem__(self, key: str, value: list[Any]) -> None:
        dict.__setitem__(self, key, value)
        if key in self._held:
            self._admit_from(self._position[key] + 1)


def admitted_view(
    ctx: StageContext, table: dict[str, Any], plan: TableColumnPlan
) -> tuple[dict[str, Any], pa.Schema, dict[str, list[Any]]]:
    """The table without its held columns, the schema of what remains, and the `keep` mapping."""
    held = {c["name"] for c in plan.held}
    columns = [c for c in table["generate_columns"] if c["name"] not in held]
    arrow = {c.column: c.arrow_type for c in ctx.admission.columns if c.table == table["name"]}
    schema = pa.schema([pa.field(c["name"], arrow[c["name"]]) for c in columns])
    keep: dict[str, list[Any]] = {c["name"]: [] for c in plan.kept}
    return {**table, "generate_columns": columns}, schema, keep


def held_batches(
    ctx: StageContext,
    table: dict[str, Any],
    plan: TableColumnPlan,
    kept_batches: list[pa.RecordBatch],
    keep: dict[str, list[Any]],
) -> tuple[pa.Schema, Iterator[pa.RecordBatch]]:
    """Compute the held columns, then give the table's schema and its full batches.

    `table` is the full table, held columns included. `kept_batches` is consumed: each batch is
    dropped as it is yielded.
    """
    name = str(table["name"])
    columns = table["generate_columns"]
    rows = int(table.get("row_count") or 0)
    held_names = frozenset(c["name"] for c in plan.held)
    data = PrefixData(columns, held_names, keep)
    numeric = numeric_plan(ctx.config, provider_snapshot=ctx.provider_snapshot)
    table_column_values(
        table,
        list(plan.held),
        data,
        rows,
        name,
        ctx.seed,
        ctx.derive_key,
        {},
        ctx.instance_default_locale,
        types=reader_types(ctx.config, provider_snapshot=ctx.provider_snapshot),
        numeric=numeric,
        policies=ctx.policies,
        key_columns=ctx.keys.opt_out,
        statistical_specs=dict(ctx.inputs.statistical_specs),
        provider_snapshot=ctx.provider_snapshot,
        reference_fanouts=None,
        lookup_lists=dict(ctx.inputs.lookup_lists),
        on_warning=ctx.on_warning,
        siblings=columns,
    )
    typed = _typed_held(ctx, name, plan, {n: data[n] for n in held_names}, numeric)
    data.clear()
    schema = _full_schema(ctx, name, columns, held_names, typed)
    return schema, _full_batches(schema, columns, held_names, typed, kept_batches, rows)


def _typed_held(
    ctx: StageContext,
    name: str,
    plan: TableColumnPlan,
    values: dict[str, list[Any]],
    numeric: Mapping[tuple[str, str], pa.DataType],
) -> pa.Table:
    """The held values as an Arrow table, typed as the whole-table route types a declined column.

    PyArrow puts the offending cell in the text of its own error. The conversion runs inside one
    `try`, only a flag leaves it, and the registered refusal is raised after the block closes, so
    the refusal holds no value and no exception context.
    """
    # A declined column is absent from `admitted_types`, so this holds only what the whole-table
    # route would give the table's other columns; the held values keep Arrow's inference.
    declared = admitted_types(
        ctx.config,
        provider_snapshot=ctx.provider_snapshot,
        lookup_lists=ctx.inputs.lookup_lists,
        numeric=numeric,
        statistical_specs=ctx.inputs.statistical_specs,
    )
    mismatch = False
    try:
        table = arrow_table(
            {c["name"]: values[c["name"]] for c in plan.held},
            table_name=name,
            statistical_specs=ctx.inputs.statistical_specs,
            declared_types=declared.get(name, {}),
            columns=plan.held,
            parent_types={},
            text_columns=provider_text_columns(ctx.config).get(name, ()),
        )
    except (pa.ArrowInvalid, pa.ArrowTypeError, OverflowError):
        mismatch = True
    if mismatch:
        from decoy_engine._execution_error import ExecutionError

        raise ExecutionError(
            code=reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH,
            message=reasons.get("runtime", reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH).summary,
        )
    if ctx.enforce_widths:
        for c in plan.held:
            width = ctx.bounds.get((name, c["name"]))
            if c.get("type") == "faker" and width is not None:
                check_width(_array_of(table.column(c["name"])), width, c["name"])
    return table.combine_chunks()


def _array_of(column: pa.ChunkedArray) -> pa.Array:
    chunks = column.chunks
    if len(chunks) == 1:
        return chunks[0]
    return pa.concat_arrays(chunks) if chunks else pa.array([], type=column.type)


def _full_schema(
    ctx: StageContext,
    name: str,
    columns: Sequence[dict[str, Any]],
    held: frozenset[str],
    typed: pa.Table,
) -> pa.Schema:
    arrow = {c.column: c.arrow_type for c in ctx.admission.columns if c.table == name}
    return pa.schema(
        [
            pa.field(
                c["name"],
                typed.schema.field(c["name"]).type if c["name"] in held else arrow[c["name"]],
            )
            for c in columns
        ]
    )


def _full_batches(
    schema: pa.Schema,
    columns: Sequence[dict[str, Any]],
    held: frozenset[str],
    typed: pa.Table,
    kept_batches: list[pa.RecordBatch],
    rows: int,
) -> Iterator[pa.RecordBatch]:
    kept_batches.reverse()
    offset = 0
    while kept_batches:
        batch = kept_batches.pop()
        size = batch.num_rows
        arrays = [
            _array_of(typed.column(c["name"]).slice(offset, size))
            if c["name"] in held
            else batch.column(c["name"])
            for c in columns
        ]
        yield pa.RecordBatch.from_arrays(arrays, schema=schema)
        offset += size
    if offset != rows:
        raise AssertionError("the held stage lost rows between its streamed batches and its layout")
