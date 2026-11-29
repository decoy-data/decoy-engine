"""Context-driven entry points for the two bounded layer-1 routes.

`run_pipeline` dispatches every layer-1 route as `execute(ctx, decision)`. These two adapters
unpack a `PipelineRunContext` + `RouteDecision` into the keyword calls that
`_pipeline_route_exec.run_sequential_route` / `run_out_of_core_route` already take, so those
executors keep their signature (existing tests and `physical` drivers call them directly and
patch them by module attribute; the calls below go through that attribute on purpose).

Nothing here decides or re-decides a route: the decision arrives finished in `RouteDecision`.
The run's post-scan models are loaded at run start (`load_post_scan_detectors`) and ride on the
context (`with_post_scan_detectors`) to the gate `execute_route` binds.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.config import post_scan_sink_kind, post_scan_sink_refusal
from decoy_engine.declared_casting._boundary import open_cast_run
from decoy_engine.execution import _pipeline_route_exec as _route_exec
from decoy_engine.execution import _pipeline_sources as _psrc
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transforms_admission import stamp_out_of_core_declined
from decoy_engine.execution.out_of_core._duckdb import bind_duckdb_run, current_duckdb_run
from decoy_engine.execution.pipeline.post_scan import attach_cast_run, tee_reader
from decoy_engine.execution.sequential._whole_table_sink import is_whole_table_sink
from decoy_engine.profile import LazySource
from decoy_engine.validators import (
    ValidationSession,
    active_validation_session,
    bind_validation_session,
    observe_sink,
)

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.progress import ProgressChannel

__all__ = [
    "complete_resident_validation",
    "deliver_resident_outputs",
    "emit_route",
    "execute_mixed_route",
    "execute_out_of_core_route",
    "execute_route",
    "execute_sequential_route",
    "load_post_scan_detectors",
    "with_post_scan_detectors",
]


def load_post_scan_detectors(config: Mapping[str, Any], file_access: Any) -> Any:
    """The run's post-scan models, loaded strictly: one that cannot run refuses before any read."""
    from decoy_engine.verification.postmask._model_findings import post_scan_detectors

    return post_scan_detectors(config, file_access=file_access)


def with_post_scan_detectors(ctx: PipelineRunContext, detectors: Any) -> PipelineRunContext:
    """`ctx` carrying the detector set loaded at run start, for the post-scan gate to use."""
    return replace(ctx, post_scan_detectors=detectors)


# Rows per batch when a lazy source is paired with its output; bounds what validation holds.
_SOURCE_BATCH_ROWS = 65_536


def _key_state_budget(ctx: PipelineRunContext) -> int:
    """The validators' own memory ceiling, resolved once. It is not charged to the generation
    ledger or the faker-pool carve."""
    from decoy_engine.execution.out_of_core import resolve_budget

    return resolve_budget(ctx.out_of_core_budget_bytes).budget_bytes


def complete_resident_validation(
    session: ValidationSession, ctx: PipelineRunContext, result: ExecutionResult
) -> ExecutionResult:
    """Finish the run's validation over the outputs a resident route returned.

    Tables no earlier observer completed are fed here; a table finalize already folded is not
    fed again. `close` then fails the run on every table no judge acted on, whoever fed it; a
    table finalize judged (raised, or covered by quarantine) is not raised twice. The report is
    stored once.
    """
    from decoy_engine.execution._pipeline_finalize import stamp_validation

    pending = session.unobserved_tables(result.outputs)
    wanted = session.paired_tables() - session.paired_fed_tables()
    every = session.reads_every_source()
    resident: dict[str, Any] = {}
    for name in pending:
        source = ctx.caller_sources.get(name) if name in wanted or every else None
        if isinstance(source, LazySource) and name in wanted:
            batches = source.iter_batches(_SOURCE_BATCH_ROWS)
            session.observe_source_batches(name, result.outputs[name], batches, source.schema)
        elif isinstance(source, pa.Table):
            resident[name] = source
    session.observe_unobserved(result.outputs, resident)
    report = session.close()
    if "validation" not in result.quality_metrics:
        stamp_validation(result.quality_metrics, ctx.config, report)
    return result


def _plain_callable_sink(sink: object) -> bool:
    """True for a callable that is not a whole-table transactional sink (the sequential route's test)."""
    return sink is not None and callable(sink) and not is_whole_table_sink(sink)


def deliver_resident_outputs(sink: object, result: ExecutionResult) -> None:
    """Hand a plain callable each resident output once, after validation and settle.

    A route that wrote through the sink (sequential, streamed) returns no outputs, so nothing
    reaches it twice; a resident route returns its tables and never calls a bare callable. A
    callable has no transaction, so there is no commit to make (and `observed_commit` stays the
    only commit site).
    """
    if not result.outputs or not _plain_callable_sink(sink):
        return
    from decoy_engine.execution._transactional_sink import _CallableSinkAdapter

    adapter = _CallableSinkAdapter(sink)
    for name, table in result.outputs.items():
        adapter.write(name, table)


def execute_route(
    ctx: PipelineRunContext, decision: RouteDecision, refusals: dict[Any, Any]
) -> ExecutionResult:
    """Layer-1 dispatch: every route is an executor over the same (ctx, decision). The result
    carries the declared-route refusals the admission layers noted while deciding."""
    from decoy_engine.declared_casting._refusals import stamp
    from decoy_engine.execution import _pipeline_full_frame
    from decoy_engine.execution.pipeline.post_scan import bind_gate, settle

    # One recorder for the whole run, the post-scan gate's connections included, so the resources
    # block lists every connection the run opened.
    with (
        bind_duckdb_run(ctx.out_of_core_threads) as recorder,
        bind_gate(ctx, decision.route if ctx.has_mask_table else "full_frame") as gate,
        bind_validation_session(
            ctx.config, key_state_budget=lambda: _key_state_budget(ctx)
        ) as session,
    ):
        if session is not None:
            # Every write the routes make goes through the observer, so the session judges the
            # bytes that are published. The sink-kind questions below see through it.
            session.bind_sources(ctx.caller_sources)
            observed = observe_sink(ctx.sink, session)
            if observed is not ctx.sink:
                ctx.publish.sink = observed
                ctx = replace(ctx, sink=observed)
        # Before any sink write or route read: a callable sink delivers on `write`. The run
        # context and the gate's snapshot have already read source metadata.
        refusal = post_scan_sink_refusal(
            ctx.config, post_scan_sink_kind(ctx.sink), deferred=gate.deferred
        )
        if refusal is not None:
            # A literal symbol keeps the ad-hoc-code sentry satisfied; the guard keeps code and
            # message in step with what the predicate returned.
            assert refusal == reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE  # noqa: S101
            raise ExecutionError(
                code=reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE,
                message=reasons.get("runtime", refusal).summary,
            )
        if ctx.has_mask_table and decision.route == "sequential":
            result = execute_sequential_route(ctx, decision)
        elif ctx.has_mask_table and decision.route == "out_of_core":
            result = execute_out_of_core_route(ctx, decision)
        elif ctx.has_mask_table and decision.route == "mixed":
            result = execute_mixed_route(ctx, decision)
        else:
            result = _pipeline_full_frame.run_full_frame_route(ctx, decision)
        if session is not None:
            result = complete_resident_validation(session, ctx, result)
        result = settle(gate, ctx, result)
        deliver_resident_outputs(ctx.sink, result)
        execution_block = result.quality_metrics.setdefault("execution", {})
        execution_block["native_threads"] = {
            "count": ctx.native_threads,
            "source": ctx.native_threads_source,
        }
        block = result.quality_metrics.get("resources", {}).get("out_of_core")
        if block is not None:
            block["applied"] = [asdict(pair) for pair in recorder.applied()]
    stamp(result.quality_metrics, refusals)
    return result


def _loader_tee() -> Any:
    """One callback for the loader's reads: the post-scan baseline and the validators' source
    rows. Each keeps its own columns of a table the loader returned, so no read is repeated."""
    session = active_validation_session()
    tees = [t for t in (tee_reader(), None if session is None else session.tee_reader()) if t]
    if len(tees) < 2:
        return tees[0] if tees else None

    def both(name: str, table: pa.Table) -> None:
        for tee in tees:
            tee(name, table)

    return both


def execute_sequential_route(ctx: PipelineRunContext, decision: RouteDecision) -> ExecutionResult:
    """Run the sequential route; the out-of-core decline (if any) is stamped on its result."""
    loader = _psrc.resolve_sequential_loader(
        ctx.source_loader,
        ctx.caller_sources,
        config=ctx.config,
        prepared=ctx.prepared.prepared,
        tee=_loader_tee(),
    )
    cast_run = open_cast_run(ctx.plan, ctx.quarantine_runtime)
    attach_cast_run(cast_run)
    try:
        sequential_result = _sequential_route(ctx, decision, loader, cast_run)
    except BaseException as failure:
        if cast_run is not None:
            cast_run.abort(failure)
        raise
    stamp_out_of_core_declined(sequential_result.quality_metrics, decision.ooc_declined)
    return sequential_result


def _sequential_route(
    ctx: PipelineRunContext, decision: RouteDecision, loader: Any, cast_run: Any
) -> ExecutionResult:
    return _route_exec.run_sequential_route(
        config=ctx.config,
        plan=ctx.plan,
        loader=loader,
        registry=ctx.registry,
        graph=ctx.graph,
        namespace_registry=ctx.namespace_registry,
        sink=ctx.sink,
        quarantine_config=ctx.config.get("quarantine"),
        route_reason=decision.route_reason,
        source_loader=ctx.source_loader,
        sources_resident=bool(ctx.caller_sources),
        fpe_chunk_count=ctx.fpe_chunk_count,
        table_kinds=ctx.table_kinds,
        explain_plan=ctx.explain_plan,
        execution_plan_decision=decision.execution_plan_decision,
        unconfigured_column_policy=ctx.projection_policy,
        key_provider=ctx.key_provider,
        native_threads=ctx.native_threads,
        cast_run=cast_run,
    )


def execute_out_of_core_route(ctx: PipelineRunContext, decision: RouteDecision) -> ExecutionResult:
    """Run the out-of-core route. `caller_sources` feeds the runner directly (TB-1: a
    `LazySource` streams natively there, no materialization)."""
    cast_run = open_cast_run(ctx.plan, ctx.quarantine_runtime)
    attach_cast_run(cast_run)
    try:
        return _out_of_core_route(ctx, decision, cast_run)
    except BaseException as failure:
        if cast_run is not None:
            cast_run.abort(failure)
        raise


def _out_of_core_route(
    ctx: PipelineRunContext, decision: RouteDecision, cast_run: Any
) -> ExecutionResult:
    """Bind the run's DuckDB thread cap once; every nested connection reads it at
    `connect_duckdb`, and the settings they applied come back on the result."""
    bound = current_duckdb_run()
    with (
        nullcontext(bound) if bound is not None else bind_duckdb_run(ctx.out_of_core_threads)
    ) as recorder:
        result = _run_out_of_core(ctx, decision, cast_run)
    result.quality_metrics.setdefault("resources", {})["out_of_core"] = {
        "thread_cap": recorder.thread_cap,
        "memory_cap_bytes": ctx.out_of_core_budget_bytes,
        "applied": [asdict(pair) for pair in recorder.applied()],
    }
    return result


def _run_out_of_core(
    ctx: PipelineRunContext, decision: RouteDecision, cast_run: Any
) -> ExecutionResult:
    return _route_exec.run_out_of_core_route(
        plan=ctx.plan,
        sources=ctx.caller_sources,
        registry=ctx.registry,
        graph=ctx.graph,
        sink=ctx.sink,
        route_reason=decision.route_reason,
        table_kinds=ctx.table_kinds,
        source_loader=ctx.source_loader,
        sources_resident=bool(ctx.caller_sources),
        budget_bytes=ctx.out_of_core_budget_bytes,
        explain_plan=ctx.explain_plan,
        execution_plan_decision=decision.execution_plan_decision,
        unconfigured_column_policy=ctx.projection_policy,
        key_provider=ctx.key_provider,
        out_of_core_reorder_threshold_rows=ctx.out_of_core_reorder_threshold_rows,
        vault_writer=ctx.vault_writer,
        config=ctx.config,
        native_threads=ctx.native_threads,
        cast_run=cast_run,
    )


def execute_mixed_route(ctx: PipelineRunContext, decision: RouteDecision) -> ExecutionResult:
    """Run the production mixed (generate + mask) route."""
    return _route_exec.run_mixed_route(ctx, decision)


def emit_route(channel: ProgressChannel, decision: Any) -> None:
    """One route event per run: the layer-1 route and, when the planner picked a
    lane below it, that lane's mode (identifiers only, no sizes or paths)."""
    plan_decision = getattr(decision, "execution_plan_decision", None)
    lane = getattr(plan_decision, "mode", None)
    if getattr(decision, "route_chunked", False):
        lane = "chunked"
    channel.route(
        str(getattr(decision, "route", "unknown")), lane=None if lane is None else str(lane)
    )
