"""The per-table stage of the unified generation core, moved out of `_streamed.py`.

`consume_table` builds one table's column streams and drains them; `generate` walks the tables in
order, reserves each stage's buffers and seals each table's key pools. Both used to be closures of
`_run_admitted` and read its locals. They now read one frozen `StageContext` that `_run_admitted`
builds once, so the stage can grow in its own module while `_streamed.py` stays under its size
limit. `key_pools` and `counts` are the run's own mutable mappings, shared with the caller, so the
seal order is unchanged.
"""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.generation._bounds import (
    accumulator_bytes,
    batch_buffer_bytes,
    key_pool_bytes,
    sink_buffer_bytes,
)
from decoy_engine.generation._column_streams import KeyPool, make_column_stream
from decoy_engine.generation.stream import checked_width, table_batches
from decoy_engine.generation.stream._column_plan import TableColumnPlan, plan_table_columns
from decoy_engine.generation.stream._held_table import admitted_view, held_batches
from decoy_engine.generation.stream._preflight import _payloads, held_stage_bytes

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

    from faker import Faker

    from decoy_engine.generation._admission import PlanAdmission
    from decoy_engine.generation._budget_ledger import GenerationBudgetLedger
    from decoy_engine.generation._streamed import _Layout
    from decoy_engine.generation.pool import KeyColumns, QualityWarning
    from decoy_engine.generation.relational import ParentRowsRegistry
    from decoy_engine.generation.stream._inputs import ColumnInputs
    from decoy_engine.progress import ProgressChannel

    Consume = Callable[[str, pa.Schema, Iterator[pa.RecordBatch]], None]


@dataclass(frozen=True)
class StageContext:
    """Everything the table stage reads from the run, named once.

    The fields are the free variables of the two closures this module replaced.
    """

    admission: PlanAdmission
    bounds: Mapping[tuple[str, str], int | None]
    config: dict[str, Any]
    derive_key: Any
    enforce_widths: bool
    inputs: ColumnInputs
    instance_default_locale: str | None
    key_pools: dict[tuple[str, str], list[Any]]
    keys: KeyColumns
    ledger: GenerationBudgetLedger
    on_warning: Callable[[QualityWarning], None] | None
    parent_rows: ParentRowsRegistry
    policies: Mapping[tuple[str, str], str]
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None
    scored_bytes: Mapping[tuple[str, str], int]
    seed: int
    batch_of: Mapping[str, int]
    counts: dict[str, int]
    index_bytes: Mapping[tuple[str, str], int]
    layout: Mapping[str, _Layout]
    layout_bytes: int
    referenced: Any
    stream_it: bool
    tables: Sequence[dict[str, Any]]
    # The run's progress channel. The same object `_run_admitted` uses for its sink and consumer,
    # so phase events and row counts land in one place.
    progress: ProgressChannel


def consume_table(
    ctx: StageContext,
    t: dict[str, Any],
    schema: pa.Schema,
    lay: _Layout,
    collectors: dict[str, KeyPool],
    consume: Consume,
    stage: ExitStack,
    keep: dict[str, list[Any]] | None = None,
) -> None:
    """Build one table's streams, drain them, and let them die on return.

    `keep` is passed on to `table_batches`: the emitted values of the columns it names are kept
    for the held stage.

    The streams (and any Faker pool they own) are locals of this frame so they are freed
    before the caller closes `stage` and releases their reservations. Holding them in the
    run-level loop kept table N's pool alive while table N+1's was built, with its charge
    already released.
    """
    name = t["name"]
    generated_by_name = {
        c.column: c.generated_type for c in ctx.admission.columns if c.table == name
    }
    generated = [generated_by_name[c["name"]] for c in t["generate_columns"]]
    scored = [c["name"] for c in t["generate_columns"] if c.get("type") == "statistical"]
    table_end = None
    if scored:
        # Lazy: the gate pulls in pandas and the quality package, which most plans never need.
        from decoy_engine.generation import _fidelity_gate
        from decoy_engine.generation.statistical._stream import StatisticalTableEnd

        table_end = StatisticalTableEnd(scored, _fidelity_gate.FIDELITY_SAMPLE_ROWS)
        # Held until the stage closes, which is after the table-end scoring.
        stage.callback(
            ctx.ledger.reserve(
                f"fidelity_sample:{name}",
                _fidelity_gate.fidelity_peak_bytes([t], ctx.scored_bytes),
            ).release
        )
    streams = [
        make_column_stream(
            c,
            table=name,
            rows=int(t.get("row_count") or 0),
            seed=ctx.seed,
            derive_key=ctx.derive_key,
            instance_default_locale=ctx.instance_default_locale,
            provider_snapshot=ctx.provider_snapshot,
            key_pools=ctx.key_pools,
            key_columns=ctx.keys.opt_out,
            ledger=ctx.ledger,
            stage=stage,
            faker_payload=ctx.bounds.get((name, c["name"])),
            numeric=g is not None and pa.types.is_integer(g),
            reference_policy=ctx.policies.get((name, c["name"])),
            on_warning=ctx.on_warning,
            inputs=ctx.inputs,
            table_end=table_end,
            parent_rows=ctx.parent_rows,
        )
        for c, g in zip(t["generate_columns"], generated, strict=True)
    ]
    widths: dict[str, int] = {}
    for c in t["generate_columns"]:
        width = checked_width(c, ctx.bounds.get((name, c["name"])), ctx.enforce_widths)
        if width is not None:
            widths[c["name"]] = width
    consume(
        name,
        schema,
        table_batches(
            t,
            schema,
            lay.sizes(),
            streams,
            widths,
            collectors,
            generated,
            sample=table_end.sample if table_end else None,
            taps=ctx.parent_rows.taps(name),
            keep=keep,
        ),
    )
    if table_end is not None:
        table_end.finish(ctx.config, t, ctx.inputs, int(t.get("row_count") or 0), ctx.on_warning)


def consume_held_table(
    ctx: StageContext,
    t: dict[str, Any],
    plan: TableColumnPlan,
    lay: _Layout,
    collectors: dict[str, KeyPool],
    consume: Consume,
    stage: ExitStack,
) -> None:
    """Stream the admitted columns, compute the held ones, and hand over the full batches."""
    admitted, schema, keep = admitted_view(ctx, t, plan)
    batches: list[pa.RecordBatch] = []
    consume_table(
        ctx, admitted, schema, lay, collectors, lambda _n, _s, b: batches.extend(b), stage, keep
    )
    full_schema, full = held_batches(ctx, t, plan, batches, keep)
    consume(t["name"], full_schema, full)


def generate(ctx: StageContext, consume: Consume) -> None:
    """Run every table's stage in order, then seal each table's key pools."""
    ledger, pg = ctx.ledger, ctx.progress
    with ExitStack() as run_stack:
        if ctx.layout_bytes:
            run_stack.callback(ledger.reserve("partition_layout", ctx.layout_bytes).release)
        for t in ctx.tables:
            name, rows = t["name"], int(t.get("row_count") or 0)
            payloads = _payloads(t, ctx.bounds)
            plan = plan_table_columns(t, ctx.admission)
            collectors: dict[str, KeyPool] = {}
            for (parent, key), size in ctx.index_bytes.items():
                if parent == name:
                    # Held to the end of the run: every child table probes it.
                    run_stack.callback(
                        ledger.reserve(f"inherit_index:{parent}.{key}", size).release
                    )
            for c in t["generate_columns"]:
                if (name, c["name"]) in ctx.referenced:
                    run_stack.callback(
                        ledger.reserve(
                            f"parent_key_pool:{name}.{c['name']}",
                            key_pool_bytes(rows, ctx.bounds.get((name, c["name"])) or 0),
                        ).release
                    )
                    collectors[c["name"]] = KeyPool()
            with ExitStack() as stage:
                stage.callback(
                    ledger.reserve(
                        f"batch_buffers:{name}", batch_buffer_bytes(payloads, ctx.batch_of[name])
                    ).release
                )
                if ctx.stream_it:
                    stage.callback(
                        ledger.reserve(
                            f"sink_buffer:{name}", sink_buffer_bytes(payloads, ctx.batch_of[name])
                        ).release
                    )
                else:
                    # The accumulator is the output itself: charged for the rest of the run.
                    run_stack.callback(
                        ledger.reserve(
                            f"accumulator:{name}", accumulator_bytes(rows, payloads)
                        ).release
                    )
                if plan.held:
                    stage.callback(
                        ledger.reserve(
                            f"held_stage:{name}",
                            held_stage_bytes(t, plan, ctx.bounds, ctx.layout[name].batches),
                        ).release
                    )
                pg_started = pg.phase_start("generate", table=name, rows_in=rows)
                if plan.held:
                    consume_held_table(ctx, t, plan, ctx.layout[name], collectors, consume, stage)
                else:
                    schema = ctx.admission.schema(name)
                    consume_table(ctx, t, schema, ctx.layout[name], collectors, consume, stage)
                pg.phase_finish("generate", pg_started, table=name, rows_out=rows)
            for col_name, pool in collectors.items():
                ctx.key_pools[(name, col_name)] = pool.seal()
            ctx.counts[name] = rows
