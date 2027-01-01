"""The one eligibility decision for table transforms on the streamed lane.

Before the prepass it asks only what transforms cannot change. After it, the ordinary router
decides on the transformed table, described like any other lazy source, and the job streams only
if that router says so. Every other outcome is the whole-table route, unchanged.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Collection, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.config import ColumnConfig, post_scan_gate_applies
from decoy_engine.execution._chunked_output_sink import decide_output_mode
from decoy_engine.execution._transforms_gate import (
    find_table_config,
    transform_bearing_mask_tables,
)
from decoy_engine.execution._transforms_table import prepare_table_ops
from decoy_engine.execution.chunked._table_ops_prepass import (
    Declined,
    TableOpsPrepass,
    named_columns,
    prepass_table_ops,
)
from decoy_engine.execution.chunked._table_ops_source import (
    PinnedSource,
    TableOpsSource,
    file_identity,
)
from decoy_engine.execution.pipeline._memory_notice import AnySink, consider, price_bytes
from decoy_engine.io.source_dates import bind_date_read
from decoy_engine.plan.column_access import plan_date_reads
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision

__all__ = ["decide_with_table_ops", "sink_would_open_the_lane"]

_Decide = Callable[["PipelineRunContext"], "RouteDecision"]

# The job is no candidate for the lane at all, so its record says nothing about it.
_NOT_A_CANDIDATE = frozenset(
    {
        "execution_mode",
        "chunking_off",
        "not_one_table",
        "source_not_lazy",
        str(reasons.route.NO_SINK),
        str(reasons.route.SINK_NOT_STREAMING),
    }
)


def _whole_table(reason: str) -> dict[str, str]:
    return {"lane": "full_frame", "reason": reason}


def _blocked(ctx: PipelineRunContext, table: str) -> str | None:
    """Why the job cannot take the lane, from what no transform changes."""
    source = ctx.caller_sources.get(table)
    if ctx.execution_mode != "auto" or ctx.stream_required:
        return "execution_mode"
    if not (ctx.auto_chunk and ctx.chunked_dispatcher_enabled):
        return "chunking_off"
    if len(ctx.table_kinds) != 1 or ctx.config.get("relationships"):
        return "not_one_table"
    if not isinstance(source, LazySource) or ctx.source_loader is not None:
        return "source_not_lazy"
    if ctx.sink is None:  # asked first: such a job is no candidate, whatever else holds
        return str(reasons.route.NO_SINK)
    # The suite compares output rows with source rows, which the ops move.
    if post_scan_gate_applies(ctx.config):
        return "resident_consumer"
    mode, why = decide_output_mode(
        sink=ctx.sink,
        dispatcher_enabled=ctx.chunked_dispatcher_enabled,
        config=dict(ctx.config),
        fidelity_report=ctx.fidelity_report,
        post_validation=ctx.post_validation,
    )
    if mode != "streamed":
        return str(why)
    if source.num_rows < ctx.auto_chunk_threshold_rows:
        return "below_threshold"
    return None


def sink_would_open_the_lane(ctx: PipelineRunContext) -> bool:
    """Whether this job, handed a streaming sink it does not have, would be a lane candidate."""
    bearing = transform_bearing_mask_tables(ctx.config)
    if ctx.sink is not None or len(bearing) != 1:
        return False
    table = next(iter(bearing))
    return _blocked(replace(ctx, sink=AnySink()), table) is None and isinstance(
        _named_by_ops(ctx, table), set
    )


def _named_by_ops(ctx: PipelineRunContext, table: str) -> set[str] | Declined:
    """The columns the ops name, or why their config alone rules the lane out."""
    source = ctx.caller_sources[table]
    assert isinstance(source, LazySource)  # noqa: S101 - `_blocked` checked it
    return named_columns(prepare_table_ops(ctx.config, table, source.schema, registry=ctx.registry))


def _price(ctx: PipelineRunContext, table: str, columns: Collection[str], rows: int) -> int | None:
    """The size model's peak for `rows` rows of `columns` of the source held whole."""
    found = next(t for t in ctx.profile.tables if t.name == table)
    part = replace(
        found, columns=tuple(c for c in found.columns if c.name in columns), row_count=rows
    )
    held = replace(ctx.profile, tables=(part,))
    return price_bytes(held, ctx.table_kinds, ctx.caller_sources, "full_frame")


def _lane_need(ctx: PipelineRunContext, table: str, made: TableOpsPrepass) -> int | None:
    """What the run holds on the lane after the prepass: its result and one chunk."""
    assert made.positions is not None and made.derived is not None  # noqa: PT018, S101
    source = ctx.caller_sources[table]
    assert isinstance(source, LazySource)  # noqa: S101
    chunk = _price(ctx, table, source.schema.names, min(made.source_rows or 0, ctx.chunk_size_rows))
    return None if chunk is None else made.positions.nbytes + made.derived.nbytes + chunk


def _executor_config(
    config: Mapping[str, Any], table: str, made: TableOpsPrepass
) -> tuple[dict[str, Any], frozenset[str]]:
    """`config` for the chunk executor: the ops are done, and a derived column without a rule is
    passed through, as the whole-table route publishes it. The second value names those columns."""
    out = copy.deepcopy(dict(config))
    found = find_table_config(out, table)
    assert found is not None  # noqa: S101 - `transform_bearing_mask_tables` named it
    assert made.derived is not None  # noqa: S101 - an accepted prepass
    ruled = {column["name"] for column in found.get("columns") or []}
    added = [name for name in made.derived.column_names if name not in ruled]
    rules = [ColumnConfig(name=name, strategy="passthrough").model_dump() for name in added]
    entry = {**found, "columns": [*(found.get("columns") or []), *rules], "transforms": []}
    out["tables"] = [entry if t.get("name") == table else t for t in out["tables"]]
    return out, frozenset(added)


def _with_source(ctx: PipelineRunContext, table: str, source: LazySource) -> PipelineRunContext:
    return replace(ctx, caller_sources={**ctx.caller_sources, table: source})


def decide_with_table_ops(
    ctx: PipelineRunContext, decide_route: _Decide
) -> tuple[PipelineRunContext, RouteDecision, dict[str, str] | None]:
    """The context and decision the run takes, and the note for a job with transforms."""
    bearing = transform_bearing_mask_tables(ctx.config)
    if len(bearing) != 1:
        return ctx, decide_route(ctx), None
    table = next(iter(bearing))
    if (reason := _blocked(ctx, table)) is not None:
        note = None if reason in _NOT_A_CANDIDATE else _whole_table(reason)
        return ctx, decide_route(ctx), note
    named = _named_by_ops(ctx, table)
    if ctx.deferred_probes is not None:
        if isinstance(named, str):  # the config alone rules the lane out
            return ctx, decide_route(ctx), _whole_table(named)
        # A plan reads footers, not data: say that the run decides this from the data.
        ctx.deferred_probes.append("table_ops")
        return ctx, decide_route(ctx), _whole_table("plan_only")
    raw = ctx.caller_sources[table]
    assert isinstance(raw, LazySource)  # noqa: S101 - `_blocked` checked it
    identity = file_identity(raw)
    # Every later read goes through this, so a replaced file is reported as changed.
    pinned = _with_source(ctx, table, PinnedSource.of(raw, identity))
    # The notice goes out before the memory is used: the prepass holds the columns the ops name.
    prepass_need = None
    if not isinstance(named, str):
        prepass_need = _price(ctx, table, named, raw.num_rows)
        consider(prepass_need, early=True)
    # The dates the job without transforms judges row by row, before the ops can drop a row.
    date_read = bind_date_read(raw.schema, plan_date_reads(ctx.plan, table, ctx.registry))
    made = prepass_table_ops(
        ctx.config,
        table,
        raw.schema,
        (
            pa.Table.from_batches([batch])
            for batch in pinned.caller_sources[table].iter_batches(ctx.chunk_size_rows)
        ),
        date_read=date_read,
        registry=ctx.registry,
    )
    if made.declined is None and len(made.positions or []):
        executor_config, added = _executor_config(ctx.config, table, made)
        source = TableOpsSource.over(raw, identity, made, executor_config, added)
        lane = _with_source(ctx, table, source)
        # Routing is the one other reader of the executor's config: it asks what that executor
        # can run. The size threshold was judged on the source rows; the kept may be fewer.
        decision = decide_route(replace(lane, config=executor_config, auto_chunk_threshold_rows=1))
        if decision.route == "full_frame" and decision.route_chunked:
            # A streamed route is not priced by the router: this is what it holds.
            needs = [n for n in (prepass_need, _lane_need(pinned, table, made)) if n is not None]
            consider(max(needs, default=None))
            return lane, decision, {"lane": "stream"}
        reason = "lane_declined"
    else:
        reason = made.declined or "no_rows_left"
    return pinned, decide_route(pinned), _whole_table(reason)
