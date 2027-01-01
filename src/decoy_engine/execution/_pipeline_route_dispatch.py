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

import sys
from collections.abc import Mapping
from contextlib import nullcontext
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Any, cast

from decoy_engine import reasons
from decoy_engine.config import post_scan_sink_kind, post_scan_sink_refusal, written_keys_admitted
from decoy_engine.execution import _pipeline_route_exec as _route_exec
from decoy_engine.execution import _pipeline_sources as _psrc
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transforms_admission import stamp_out_of_core_declined
from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution.out_of_core._duckdb import bind_duckdb_run, current_duckdb_run
from decoy_engine.execution.pipeline._memory_notice import relaxed
from decoy_engine.execution.pipeline._route_plan import planned_lane
from decoy_engine.execution.pipeline.post_scan import (
    WrittenKeys,
    open_gated_cast_run,
    tee_reader,
    unreadable_inputs,
)
from decoy_engine.execution.sequential._whole_table_sink import is_whole_table_sink
from decoy_engine.validators import (
    ValidationSession,
    bind_validation_session,
    observe_sink,
)

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution.pipeline.post_scan import PostScanGate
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


def _key_state_budget(ctx: PipelineRunContext) -> int:
    """The validators' own memory ceiling, resolved once. It is not charged to the generation
    ledger or the faker-pool carve."""
    from decoy_engine.execution.out_of_core import resolve_budget

    return resolve_budget(ctx.out_of_core_budget_bytes).budget_bytes


def complete_resident_validation(
    session: ValidationSession, ctx: PipelineRunContext, result: ExecutionResult
) -> ExecutionResult:
    """Close the run's validation after the route returned, and stamp the report once.

    Every route has fed and judged its tables at its validation point before it sealed; `close`
    here refuses a table no route fed and raises a verdict no judge acted on. It is idempotent.
    """
    from decoy_engine.execution._pipeline_finalize import stamp_validation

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


def _checks_written_keys(
    ctx: PipelineRunContext, decision: RouteDecision, gate: PostScanGate
) -> bool:
    """Whether to keep the keys this run writes, for a sink that asks for them to be checked.

    The sequential and out_of_core routes write to a sink whenever there is one, so a run they
    cannot check or take back is refused here, before anything is written. The other routes
    decide their output mode later (`OutputPublish.start_streaming`) or hand their outputs back,
    and `PostScanGate.before_commit` refuses any commit that got past both. A plain callable
    is handed those outputs, so it is refused when the gate could only report on them."""
    if getattr(ctx.sink, "gate_checks_written_keys", False) is not True or not gate.required:
        return False
    if ctx.has_mask_table and decision.route in ("sequential", "out_of_core"):
        if (
            not gate.deferred
            and is_whole_table_sink(ctx.sink)
            and callable(getattr(ctx.sink, "write_batches", None))
            and written_keys_admitted(
                ctx.config,
                ctx.caller_sources,
                post_validation=ctx.post_validation,
                fidelity_report=ctx.fidelity_report,
            )
        ):
            return True
    elif not (gate.deferred and _plain_callable_sink(ctx.sink)):
        return False
    WrittenKeys.refuse_if_asked(ctx.sink)
    return False


def _read_before_gate(ctx: PipelineRunContext, decision: RouteDecision) -> PipelineRunContext:
    """`ctx` with its tables read, for a held job the memory rule let run whose inputs the
    post-scan gate could not read back: a lazy table that declares transforms.

    The gate must be bound over what the run reads, or it defers and judges nothing. The tables
    are loaded and transformed once, here, which the full-frame route would do anyway."""
    if decision.route != "full_frame" or not relaxed():
        return ctx
    # A loader job is admitted only as it was before this rule, and keeps its report-only check.
    if ctx.source_loader is not None or not unreadable_inputs(ctx):
        return ctx
    bearing = transform_bearing_mask_tables(ctx.config)
    tables = _psrc.resolve_resident_sources(
        ctx.caller_sources,
        source_loader=None,
        required_tables=[name for name, kind in ctx.table_kinds.items() if kind == "mask"],
        config=ctx.config,
        prepared=ctx.prepared.prepared,
    )
    prepared = replace(
        ctx.prepared, sources=tables, prepared=ctx.prepared.prepared | bearing, lazy=frozenset()
    )
    return replace(ctx, caller_sources=tables, prepared=prepared)


def execute_route(
    ctx: PipelineRunContext, decision: RouteDecision, refusals: dict[Any, Any]
) -> ExecutionResult:
    """Layer-1 dispatch: every route is an executor over the same (ctx, decision). The result
    carries the declared-route refusals the admission layers noted while deciding."""
    from decoy_engine.declared_casting._refusals import stamp
    from decoy_engine.execution import _pipeline_full_frame
    from decoy_engine.execution.pipeline.post_scan import bind_gate, settle

    ctx = _read_before_gate(ctx, decision)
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
            observed = observe_sink(ctx.sink, session)
            if observed is not ctx.sink:
                ctx.publish.sink = observed
                ctx = replace(ctx, sink=observed)
        if _checks_written_keys(ctx, decision, gate):
            # Observed last, so the keys kept are the ones the sink received. Reorder stays off:
            # the join the resident run uses is the one shown to give the same bytes.
            observed = observe_sink(ctx.sink, cast("Any", gate.watch_writes()))
            ctx.publish.sink = observed
            ctx = replace(ctx, sink=observed, out_of_core_reorder_threshold_rows=sys.maxsize)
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


def execute_sequential_route(ctx: PipelineRunContext, decision: RouteDecision) -> ExecutionResult:
    """Run the sequential route; the out-of-core decline (if any) is stamped on its result."""
    loader = _psrc.resolve_sequential_loader(
        ctx.source_loader,
        ctx.caller_sources,
        config=ctx.config,
        prepared=ctx.prepared.prepared,
        tee=tee_reader(),
    )
    cast_run = open_gated_cast_run(ctx.plan, ctx.quarantine_runtime)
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
    cast_run = open_gated_cast_run(ctx.plan, ctx.quarantine_runtime)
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


def emit_route(channel: ProgressChannel, decision: RouteDecision) -> None:
    """One route event per run: the layer-1 route and the planned lane (`"chunked"` or none).
    The lane is the plan's, never the chunk class (identifiers only, no sizes or paths)."""
    channel.route(decision.route, lane=planned_lane(decision))
