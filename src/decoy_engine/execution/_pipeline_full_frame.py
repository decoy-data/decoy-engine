"""The full_frame layer-1 route executor, peer to the sequential and out-of-core executors.

This is the old inline tail of `run_pipeline`: build the route-local state, offer the job to the
unified-slice fast lane, and otherwise run the generate + mask steps, stitch, finalize,
stamp telemetry, run post-validation and publish.

Route-local state is created HERE and nowhere earlier. `resident_sources` materializes every
source and the `PoolCache` is the job's single Faker-pool cache, shared by the unified lane and
the full-frame oracle so a pool's provider code runs at most once even if the lane reroutes.
Creating either before a bounded route could return or reject would load data that route never
reads.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.declared_casting._boundary import remap_row_errors
from decoy_engine.execution import _pipeline_finalize, _pipeline_generate_mask, _unified_slice
from decoy_engine.execution import _pipeline_route_exec as _route_exec
from decoy_engine.execution import _pipeline_sources as _psrc
from decoy_engine.execution._adapter import ExecutionResult
from decoy_engine.execution._operator_registry import PANDAS_ORACLE
from decoy_engine.execution._stitch import stitch_generate_mask_outputs
from decoy_engine.execution._transforms_admission import stamp_out_of_core_declined
from decoy_engine.execution.pipeline._validation_point import judge_then_seal
from decoy_engine.execution.pipeline.post_scan import active_gate
from decoy_engine.generation.pool import PoolCache

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.profile import LazySource

__all__ = ["run_full_frame_route"]


_PASSTHROUGH = "passthrough"


def _full_frame_backends(
    ctx: PipelineRunContext, decision: RouteDecision, sources: Mapping[str, Any]
) -> dict[str, Any] | None:
    """The backend evidence of the whole-frame adapter, or None when it masked no column.

    The adapter runs every mask table that no lane took: all of them on a plain full-frame
    run, the split's `full_frame` group on a partial split, none under the single-table lane or
    a stream run. A generated table, a table with no rows and a passthrough column are never
    handed to a kernel, so none of them is evidence. The adapter masks every such column on
    pandas, so the backend is the oracle's."""
    if decision.route_chunked or decision.stream is not None:
        return None
    dispatched = set(decision.split.dispatched) if decision.split is not None else set()
    columns: list[dict[str, str]] = []
    for table, seed in ctx.plan.seed_envelope.per_table:
        if ctx.table_kinds.get(table) != "mask" or table in dispatched:
            continue
        if getattr(sources.get(table), "num_rows", None) == 0:
            continue
        names = [c for c, col in seed.per_column if col.strategy != _PASSTHROUGH]
        names += [c for _, group in seed.per_group for c in group.coherent_columns]
        columns.extend(
            {"table": table, "column": c, "executed_backend": PANDAS_ORACLE}
            for c in dict.fromkeys(names)
        )
    return {"columns": columns} if columns else None


def _render_and_seal(
    cast_run: Any,
    result: ExecutionResult,
    *,
    sources: Mapping[str, pa.Table | LazySource],
    table_kinds: Mapping[str, str],
    config: dict[str, Any],
) -> ExecutionResult:
    """F06 for a lane that returns a finished result: render its outputs, judge them, then seal
    last. Validators and the gate speak after the render and before the seal, in full-frame's
    order, so a failure leaves no sealed artifact; with no cast run they judge the outputs as
    they are."""
    aligned: Mapping[str, Any] = sources
    if cast_run is not None:
        outputs, aligned, _ = cast_run.post_mask(result.outputs, sources)
        result = dataclasses.replace(result, outputs=outputs)
    outputs, _ = _pipeline_finalize.finalize_validators_and_quarantine(
        dict(result.outputs),
        config=config,
        caller_sources=aligned,
        mask_row_errors=(),
        quality_metrics=result.quality_metrics,
    )
    result = dataclasses.replace(result, outputs=outputs)
    if (gate := active_gate()) is not None:
        gate.run_resident(result.outputs, sources, table_kinds)
    token = judge_then_seal(cast_run, result.quality_metrics, outputs=result.outputs)
    return result if cast_run is None else dataclasses.replace(result, quarantine_access=token)


def run_full_frame_route(
    ctx: PipelineRunContext,
    decision: RouteDecision,
    *,
    pregenerated: dict[str, pa.Table] | None = None,
    pregenerated_warnings: tuple[Any, ...] = (),
    pregenerated_route: Any = None,
) -> ExecutionResult:
    """`pregenerated` hands over generate outputs a prior route already built (the mixed
    route's runtime decline), so generation is never run twice; `pregenerated_warnings` hands
    over the warnings that generation raised; `pregenerated_route` hands over the route it took.

    A job with declared columns applies the F06 boundary here (pre-mask cast, post-mask format);
    any failure aborts the protected-quarantine session so no partial artifact survives."""
    from decoy_engine.declared_casting._boundary import open_cast_run
    from decoy_engine.declared_casting._eligibility import declared_route_guard

    declared_route_guard("full_frame", plan=ctx.plan, raise_on_decline=False)
    cast_run = open_cast_run(ctx.plan, ctx.quarantine_runtime)
    try:
        return _run_full_frame(
            ctx,
            decision,
            pregenerated=pregenerated,
            pregenerated_warnings=pregenerated_warnings,
            pregenerated_route=pregenerated_route,
            cast_run=cast_run,
        )
    except BaseException as failure:
        if cast_run is not None:
            cast_run.abort(failure)
        raise


def _run_full_frame(
    ctx: PipelineRunContext,
    decision: RouteDecision,
    *,
    pregenerated: dict[str, pa.Table] | None,
    pregenerated_warnings: tuple[Any, ...],
    pregenerated_route: Any,
    cast_run: Any,
) -> ExecutionResult:
    # TB-1: only full_frame / auto-chunk below needs every source resident, and a loader-backed
    # job diverted here must still get its mask tables through the loader. A lazy route or
    # split candidate stays lazy (`keep_lazy`); the unified slice sees the rest as tables.
    resident_sources = _psrc.resolve_resident_sources(
        ctx.caller_sources,
        source_loader=ctx.source_loader,
        required_tables=[name for name, kind in ctx.table_kinds.items() if kind == "mask"],
        config=ctx.config,
        prepared=ctx.prepared.prepared,
        keep_lazy=decision.keep_lazy,
    )
    if cast_run is not None and not decision.route_chunked:
        # F06 pre-mask boundary: the one place a declared lexeme becomes a typed value. A chunked
        # job casts each chunk inside its lane instead, so the full table is never typed twice.
        resident_sources = cast_run.pre_mask(resident_sources)
    caller_sources = {k: v for k, v in resident_sources.items() if k in ctx.caller_sources}

    pool_cache = PoolCache()
    unified_slice_result = _unified_slice.maybe_run_unified_slice(  # Task 4.5
        ctx=ctx, decision=decision, caller_sources=caller_sources, pool_cache=pool_cache
    )
    if isinstance(unified_slice_result, ExecutionResult):
        return _render_and_seal(
            cast_run,
            unified_slice_result,
            sources=caller_sources,
            table_kinds=ctx.table_kinds,
            config=ctx.config,
        )
    # A record means the lane was on offer and the table runs below instead; None means no offer.
    declined = unified_slice_result

    publish = ctx.publish
    with publish:
        # Steps 1-2 (generate-kind tables, then mask-kind tables) live in
        # `_pipeline_generate_mask.run_generate_and_mask_steps` (LOC ceiling).
        # A value pandas cannot hold in a source column fails at the conversion
        # (`to_pandas_fk_safe`) with a coded error naming the table and column.
        step = _pipeline_generate_mask.run_generate_and_mask_steps(
            has_generate_table=ctx.has_generate_table,
            has_mask_table=ctx.has_mask_table,
            plan=ctx.plan,
            derive_key=ctx.derive_key,
            instance_default_locale=ctx.instance_default_locale,
            provider_snapshot=ctx.provider_snapshot,
            resident_sources=resident_sources,
            keep_lazy=decision.keep_lazy,
            route_chunked=decision.route_chunked,
            split=decision.split,
            table_kinds=ctx.table_kinds,
            config=ctx.config,
            engine_version=ctx.engine_version,
            registry=ctx.registry,
            adapter=ctx.adapter,
            vault_writer=ctx.vault_writer,
            token_vault_writer=ctx.token_vault_writer,
            chunk_size_rows=ctx.chunk_size_rows,
            native_threads=ctx.native_threads,
            pool_cache=pool_cache,
            chunked_dispatcher_enabled=ctx.chunked_dispatcher_enabled,
            multi_table_dispatch_enabled=ctx.multi_table_dispatch_enabled,
            key_provider=ctx.key_provider,
            graph=ctx.graph,
            namespace_registry=ctx.namespace_registry,
            unconfigured_column_policy=ctx.projection_policy,
            generate_output_tables=ctx.generate_output_tables,
            resolved_substrate=ctx.resolved_substrate,
            fpe_chunk_count=ctx.fpe_chunk_count,
            auto_chunk=ctx.auto_chunk,
            auto_chunk_threshold_rows=ctx.auto_chunk_threshold_rows,
            execution_plan_decision=decision.execution_plan_decision,
            fidelity_report=ctx.fidelity_report,
            now_iso=ctx.now_iso,
            publish=publish,
            pregenerated=pregenerated,
            pregenerated_warnings=pregenerated_warnings,
            pregenerated_route=pregenerated_route,
            cast_run=cast_run,
            stream=decision.stream,
        )
        # What ran is read before `post_mask` swaps in the surviving rows: a table the adapter
        # masked is evidence even when every row is dropped afterwards.
        ran_backends = _full_frame_backends(ctx, decision, step.sources)
        # Membership scans read the source from before post-mask quarantine drops rows.
        full_sources = step.sources if cast_run is None else cast_run.full_sources(step.sources)
        if cast_run is not None and decision.route_chunked:
            # The lane rendered each chunk; finalize still needs companion rows aligned to it.
            step = dataclasses.replace(
                step, sources=cast_run.align_sources(step.sources, step.mask_outputs)
            )
        elif cast_run is not None:
            outs, srcs, kept = cast_run.post_mask(step.mask_outputs, step.sources)
            step = dataclasses.replace(
                step,
                mask_outputs=outs,
                sources=srcs,
                mask_row_errors=remap_row_errors(step.mask_row_errors, kept),
            )
        # Step 3: stitch the outputs together via the shared helper both this
        # oracle and the shadow coordinator's mixed dispatch call, so "mask wins
        # ties" cannot drift between the two (Task 4.6 slice 5b-i).
        outputs: dict[str, pa.Table] = stitch_generate_mask_outputs(
            step.generate_outputs, step.mask_outputs
        )

        # BF1: namespace the fidelity reports under the existing free-form
        # quality_metrics dict (already plumbed to the platform manifest).
        # Additive + default-OFF: when the flag is off, fidelity_reports is
        # empty and quality_metrics is untouched.
        quality_metrics: dict[str, Any] = dict(step.mask_quality_metrics)
        if step.fidelity_reports:
            quality_metrics["fidelity_reports"] = step.fidelity_reports

        # SP-05 job-level validators (P5.INFRA.4) + D8 combined quarantine pass;
        # see `_pipeline_finalize.finalize_validators_and_quarantine` for the
        # full "why" (trap T5, LOW-1 raise-before-write ordering, etc). Mutates
        # `quality_metrics` in place and returns the (possibly quarantine-filtered) outputs.
        outputs, quarantine_removed = _pipeline_finalize.finalize_validators_and_quarantine(
            outputs,
            config=ctx.config,
            caller_sources=step.sources,
            mask_row_errors=step.mask_row_errors,
            quality_metrics=quality_metrics,
        )

        # S2: full-frame execution telemetry (the sequential route returned
        # early with its own telemetry).
        quality_metrics["execution"] = _route_exec.execution_telemetry(
            route="full_frame",
            route_reason=decision.route_reason,
            sink=publish.active_sink,
            source_loader=None,
            sources_resident=True,
            inputs_streamed=step.inputs_streamed,
        )
        stamp_out_of_core_declined(quality_metrics, decision.ooc_declined)
        if ran_backends is not None:
            quality_metrics["full_frame_backends"] = ran_backends
        if declined is not None:
            quality_metrics[_unified_slice.DECLINE_KEY] = (
                _unified_slice.unified_slice_decline_block(declined, ctx.config)
            )

        result = ExecutionResult(
            outputs=outputs,
            timings=step.mask_timings,
            boundary_conversion_ms=step.mask_conversion_ms,
            warnings=(*step.generate_warnings, *step.mask_warnings),
            quality_metrics=quality_metrics,
            table_kinds=ctx.table_kinds,
            row_errors=step.mask_row_errors,
        )

        # A1: opt-in post-execution scan suite. Runs only on this full-frame finalize
        # branch -- routing declined the sequential / out-of-core / unified-slice
        # early returns for an opted-in job, so this is the one seam it reaches.
        # Default-OFF returns before touching the result (byte-identical).
        _pipeline_finalize.compute_post_validation(
            result,
            plan=ctx.plan,
            sources=step.sources,
            full_sources=full_sources,
            quarantine_row_mask=quarantine_removed,
            profile=ctx.profile,
            registry=ctx.registry,
            relationship_graph=ctx.graph,
            namespace_registry=ctx.namespace_registry,
            post_validation=ctx.post_validation,
            post_validation_skip=ctx.post_validation_skip,
            post_validation_sample_size=ctx.post_validation_sample_size,
            post_validation_enforce=ctx.post_validation_enforce,
            cast_dropped_tables=(
                cast_run.rows_dropped_tables() if cast_run is not None else frozenset()
            ),
            mask_bounded=step.mask_bounded,
        )
        # Before the cast run seals and before the commit: a block commits nothing. An executor
        # called outside `execute_route` has no bound gate.
        if (gate := active_gate()) is not None:
            gate.run_resident(outputs, step.sources, ctx.table_kinds)
        # Seal only once nothing failure-capable remains but the publish itself; a failure from
        # here on still discards the sealed artifact through cast_run.abort().
        quarantine_token = judge_then_seal(
            cast_run, result.quality_metrics, sink=publish.active_sink, outputs=outputs
        )
        if cast_run is not None:
            result = dataclasses.replace(result, quarantine_access=quarantine_token)
        receipt = publish.commit()  # B6a: the run's last action; inert unless this run streamed
        return dataclasses.replace(result, publication_receipt=receipt)
