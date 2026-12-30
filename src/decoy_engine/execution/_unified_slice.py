"""Task 4.5: the unified-slice production lane -- the DEFAULT-ON (activated
2026-09-20; `unified_slice_enabled=True`) per-run-flag route that runs one bounded
slice (a single non-FK Parquet mask table, the four native scalar strategies, a
resident `pa.Table` source) through the 4.3 physical plan + 4.4 shadow coordinator,
returning `ExecutionResult(outputs= ...)` identically to the pandas full-frame
route. An inert sink (the one the platform worker always attaches) is admitted
since it is never consumed on the full-frame route; a caller can force the legacy
route with `unified_slice_enabled=False`.

Shape: a per-run flag, a conservative admission predicate, and an early return of a complete
`ExecutionResult` when admitted, `None` (a single value, not a tuple -- see
`maybe_run_unified_slice`'s docstring) when not.

D1: imports are kept local so a flag-off caller never pulls in
`execution.physical`. Every
function below that reaches into `decoy_engine.execution.physical` (which imports eagerly,
`physical/__init__.py:62-97`) does so import-local, and NONE of those functions run before
`maybe_run_unified_slice` has already confirmed the flag is on and
`_unified_slice_admission.cheap_admission` (which has zero `execution.physical` reach) has
already admitted. A flag-off caller therefore never imports `execution.physical` at all --
proved by `tests/physical/test_unified_slice_inertness.py`.

The admission predicate itself (D3) lives in `_unified_slice_admission.py`, split out to hold
this module's own size under the ~600-LOC orchestration cap (CONTRIBUTING.md);
this module owns D6/D7/D8's execution + activation + exception-boundary concerns
and the one `run_pipeline` call site.

The full_frame executor (`_pipeline_full_frame.run_full_frame_route`) is the one caller. It
passes the typed `PipelineRunContext` and `RouteDecision` to `maybe_run_unified_slice`; the
`locals()` forwarding that used to stand in for a typed carrier is gone, and its import-time
signature-drift check is replaced by `tests/unit/execution/test_pipeline_run_context_boundary.py`.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any, cast

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.errors import DecoyError
from decoy_engine.execution import _guards
from decoy_engine.execution import _unified_slice_admission as _admission
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._row_errors import RowErrorRecord
from decoy_engine.execution._substrate import start_resident_mask_phase
from decoy_engine.execution._unified_slice_when import compute_when_masks
from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineCode,
    RouteDeclineRecord,
    table_decline,
)
from decoy_engine.execution.native._when_admission import table_column_entries
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.io.bounded_reader import (
    SourceDateTypeUnsupportedError,
    SourceDateUnrepresentableError,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    import numpy as np

    from decoy_engine.execution._adapter import ExecutionAdapter, ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution._planner import ExecutionPlan
    from decoy_engine.execution.physical._plan import PhysicalNode
    from decoy_engine.execution.pipeline import ResidentFit
    from decoy_engine.generation.pool import PoolCache
    from decoy_engine.keyprovider import KeyProvider
    from decoy_engine.plan._types import Plan
    from decoy_engine.profile._readers import LazySource
    from decoy_engine.profile._types import Profile
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.relationships import RelationshipGraph

__all__ = [
    "DECLINE_KEY",
    "UnifiedSliceInvariantError",
    "maybe_run_unified_slice",
    "unified_slice_decline_block",
]

# The one quality_metrics leaf D7's completed-execution evidence lands
# under; the differential parity harness (D9) asserts it present flag-on,
# absent flag-off, and compares every OTHER quality_metrics leaf exactly.
QUALITY_METRICS_KEY = "unified_slice_activation"
# The leaf a declined or rerouted run carries instead: the first cause, never a value.
DECLINE_KEY = "unified_slice_decline"

_logger = logging.getLogger(__name__)
_REROUTE_LOG = "unified_slice_unexpected_exception_reroute exc_type=%s table=%s"
# The only exceptions that send an admitted slice back to the pandas oracle (PROP-FALLBACK A5).
# Arrow refuses data the oracle accepts (a mixed-type object column), and the lane holds the
# shadow snapshot and the reconstructed output together, so its peak memory is above the
# oracle's: the oracle completes both runs. `ArrowCapacityError` (a column past 2 GiB) is
# its own class, not an `ArrowInvalid`. The Arrow classes are named exactly because they
# subclass ValueError and TypeError, which must propagate. Everything else is a lane bug or a
# user error the oracle raises too; it reaches the caller unchanged.
_REROUTABLE = (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowCapacityError, MemoryError)


class UnifiedSliceInvariantError(DecoyError):
    """Fail-closed boundary error for the unified-slice lane (D8).

    Raised ONLY once a job has already been ADMITTED: a coded
    `ShadowDifference` from the coordinator, or completed-execution evidence
    (D7) that does not match what admission planned. Either one means the
    admission predicate itself has a bug -- a real, otherwise-normal job
    reached execution when it should have declined -- not that this
    particular job failed for an ordinary reason. Deliberately NOT
    `ExecutionError` (the user-facing coded execution boundary,
    `execution/_errors.py:19-25`): a caller must never be able to catch this
    the way it catches a normal masking failure. Not exported publicly.
    Precedent: `NativeChunkSchemaDriftError` (`execution/native/_chunk_
    schema.py:17-35`), a sibling private `DecoyError` subclass raised by
    another lane's own internal-consistency guard.
    """

    code: str = reasons.runtime.UNIFIED_SLICE_INVARIANT_VIOLATION


def unified_slice_decline_block(record: RouteDeclineRecord, config: Any) -> dict[str, Any]:
    """`quality_metrics[DECLINE_KEY]`: the record plus the configured strategy name of its
    column (None for a table-wide cause). Schema identifiers and a registered code only."""
    strategy = None
    if record.column is not None:
        entry = next(
            (
                e
                for e in table_column_entries(config, record.table)
                if e.get("name") == record.column
            ),
            None,
        )
        found = entry.get("strategy") if entry is not None else None
        strategy = found if isinstance(found, str) else None
    return {**record.to_payload(), "strategy": strategy}


def _typed_warnings(items: tuple[object, ...]) -> tuple[QualityWarning, ...]:
    """`ShadowRunResult.warnings` is typed `tuple[object, ...]` purely for
    shape parity with the oracle's `ExecutionResult` (`_shadow_coordinator.
    py`'s own docstring); every strategy this slice admits is zero-
    diagnostic, so it is always empty in practice. Asserts the runtime type
    rather than a bare cast, so a future non-empty shadow warning of the
    wrong shape fails loudly here instead of reaching a caller silently
    mistyped."""
    for item in items:
        if not isinstance(item, QualityWarning):
            raise UnifiedSliceInvariantError(
                f"unified slice: coordinator emitted a non-QualityWarning warning: {item!r}"
            )
    return items  # type: ignore[return-value]  # narrowed by the loop above


def _typed_row_errors(items: tuple[object, ...]) -> tuple[RowErrorRecord, ...]:
    """The `row_errors` counterpart to `_typed_warnings`; see its docstring."""
    for item in items:
        if not isinstance(item, RowErrorRecord):
            raise UnifiedSliceInvariantError(
                f"unified slice: coordinator emitted a non-RowErrorRecord row error: {item!r}"
            )
    return items  # type: ignore[return-value]  # narrowed by the loop above


def _source_shaped_outputs(
    candidate: _admission.CheapCandidate,
    *,
    config: dict[str, Any],
    registry: ProviderRegistry,
    masked_table: pa.Table,
    nodes: tuple[PhysicalNode, ...],
    when_selected: Mapping[str, np.ndarray[Any, np.dtype[np.bool_]]],
) -> tuple[dict[str, pa.Table], float]:
    """The lane's output in the source's shape (see `reconstruct_source_shaped_output`), and
    `boundary_conversion_ms`, which covers this step."""
    bridge_t0 = time.perf_counter()
    from decoy_engine.execution._chunked_carry import passthrough_columns
    from decoy_engine.execution._faker_degenerate_pin import deterministic_faker_pin_columns
    from decoy_engine.execution._unified_slice_evidence import reconstruct_source_shaped_output

    # `candidate.source` is the resident `pa.Table`; the caller's `is not` identity check
    # narrows its static type to a union, so cast it back.
    source_table = cast("pa.Table", candidate.source)
    source_schema = source_table.schema
    outputs = reconstruct_source_shaped_output(
        table=candidate.table,
        frame=candidate.source_frame,
        source=source_table,
        untouched=passthrough_columns(
            config, table=candidate.table, names=source_schema.names, registry=registry
        ),
        masked_table=masked_table,
        nodes=nodes,
        when_selected=when_selected,
        degenerate_pin=deterministic_faker_pin_columns(
            config, candidate.table, source_schema, registry
        ),
    )
    return outputs, candidate.boundary_conversion_ms + (time.perf_counter() - bridge_t0) * 1000.0


def _execute_admitted(
    *,
    candidate: _admission.CheapCandidate,
    config: dict[str, Any],
    plan: Plan,
    profile: Profile,
    registry: ProviderRegistry,
    graph: RelationshipGraph,
    table_kinds: dict[str, str],
    caller_sources: Mapping[str, pa.Table | LazySource],
    execution_mode: str,
    fidelity_report: bool,
    vault_writer: Any,
    auto_chunk: bool,
    chunk_size_rows: int,
    auto_chunk_threshold_rows: int,
    out_of_core_threshold_rows: int,
    full_frame_reject_rows: int,
    use_byte_estimate_routing: bool,
    use_probe_routing: bool,
    fpe_chunk_count: int,
    adapter: ExecutionAdapter,
    out_of_core_reorder_threshold_rows: int | None,
    out_of_core_budget_bytes: int | None,
    engine_version: str,
    key_provider: KeyProvider | None,
    route_reason: str,
    resolved_substrate: str,
    explain_plan: bool,
    execution_plan_decision: ExecutionPlan | None,
    pool_cache: PoolCache,
    native_threads: int,
    chunked_dispatcher_enabled: bool,
    resident_fit: ResidentFit | None = None,
) -> ExecutionResult | RouteDeclineRecord:
    """Everything past the cheap admission gate: build the LIVE (D4)
    `PhysicalPlanInputs`, compile the real physical plan, run the remaining
    admission checks against it, and -- only if every one holds -- execute
    through the 4.4 coordinator and assemble the returned `ExecutionResult`.
    First `execution.physical` reach in this module's call chain.

    Accepts `resolved_substrate` from the caller (`run_pipeline` sets it once
    on the context) so admission and execution agree on one adapter label.
    `adapter` is `run_pipeline`'s own up-front selection, reused for
    `stamp_execution_metrics` parity rather than selected a second time.
    """

    from decoy_engine.execution import _pipeline_finalize, _pipeline_route_exec
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._unified_slice_evidence import assemble_node_evidence
    from decoy_engine.execution.physical._activation import build_unified_slice_activation
    from decoy_engine.execution.physical._compiler import compile_physical_plan
    from decoy_engine.execution.physical._live_inputs import build_live_physical_plan_inputs
    from decoy_engine.execution.physical._shadow_context import ShadowContext
    from decoy_engine.execution.physical._shadow_coordinator import ShadowCoordinator
    from decoy_engine.execution.physical._shadow_diff_codes import (
        FAKER_POOL_NON_STRING_OUTPUT,
        PoolBuildFailed,
        ShadowDifference,
    )
    from decoy_engine.execution.physical._shadow_snapshot import capture_shadow_snapshot
    from decoy_engine.instrumentation.timing import TimingCollector, use_collector

    pool_failure: Exception | None = None
    try:
        inputs = build_live_physical_plan_inputs(
            config=config,
            plan=plan,
            profile=profile,
            registry=registry,
            graph=graph,
            table_kinds=table_kinds,
            caller_sources={**caller_sources, candidate.table: candidate.execution_source},
            resolved_substrate=resolved_substrate,
            execution_mode=execution_mode,
            fidelity_report=fidelity_report,
            vault_writer_present=vault_writer is not None,
            sink_resident=None,
            auto_chunk=auto_chunk,
            chunk_size_rows=chunk_size_rows,
            auto_chunk_threshold_rows=auto_chunk_threshold_rows,
            out_of_core_threshold_rows=out_of_core_threshold_rows,
            full_frame_reject_rows=full_frame_reject_rows,
            use_byte_estimate_routing=use_byte_estimate_routing,
            use_probe_routing=use_probe_routing,
            fpe_chunk_count=fpe_chunk_count,
            out_of_core_reorder_threshold_rows=out_of_core_reorder_threshold_rows,
            out_of_core_budget_bytes=out_of_core_budget_bytes,
            engine_version=engine_version,
            chunked_dispatcher_enabled=chunked_dispatcher_enabled,
            resident_fit=resident_fit,
        )
        physical_plan = compile_physical_plan(inputs)

        # Binding types are read from the table the plan compiled against; the
        # resident gate only proves parity if that is the exact table we mask.
        if (
            caller_sources.get(candidate.table) is not candidate.source
            or inputs.caller_sources.get(candidate.table) is not candidate.execution_source
        ):
            return table_decline(RouteDeclineCode.SLICE_SOURCE_IDENTITY_CHANGED, candidate.table)

        physical_table = _admission.resident_contract_admission(
            physical_plan,
            table=candidate.table,
            source=candidate.execution_source,
            plan=plan,
            registry=registry,
            graph=graph,
            frame_names=candidate.frame_columns,
        )
        if isinstance(physical_table, RouteDeclineRecord):
            return physical_table

        activation = build_unified_slice_activation(
            physical_plan,
            table=candidate.table,
            legacy_disposition="full_frame",
            unified_slice_enabled=True,
        )

        # The slice feeds its rendered bytes to the run's session (`_render_and_seal`).
        ctx = ShadowContext.from_key_provider(
            plan=plan,
            key_provider=key_provider,
            native_threads=native_threads,
            validation_owner="unified_slice",
        )
        snapshot = capture_shadow_snapshot({candidate.table: candidate.execution_source})

        try:
            when = compute_when_masks(candidate.source_frame, physical_table.nodes)
        except StrategyError:
            # The masks are all computed before the first node runs, so a failing predicate
            # can pre-empt an earlier node's failure. Decline so the oracle raises its own
            # first error, in its own order. The decline is returned after the handler
            # closes, so no cause or context carries the predicate.
            when = None
        if when is None:
            return table_decline(RouteDeclineCode.SLICE_RUNTIME_REROUTE, candidate.table)
        collector = TimingCollector()
        try:
            finish_mask = start_resident_mask_phase(len(candidate.source_frame))
            with use_collector(collector):
                shadow_result = ShadowCoordinator(
                    ctx=ctx, registry=inputs.registry, pool_cache=pool_cache
                ).run(physical_plan, snapshot, when_masks=when.arrow)
        except ShadowDifference as exc:
            if exc.code == FAKER_POOL_NON_STRING_OUTPUT:
                # A rebound provider yielded non-strings. The pool is already in
                # the shared cache, so the oracle reuses it without a second
                # provider call, and nothing has been published yet.
                _logger.info(
                    "unified_slice_faker_non_string_pool_reroute table=%s", candidate.table
                )
                return table_decline(
                    RouteDeclineCode.FAKER_PROVIDER_OUTPUT_NOT_STRING, candidate.table
                )
            # D8: an admitted job's execution boundary. Admission already
            # preflighted companion availability, node binding, coverage, and
            # invariants, so reaching a coded `ShadowDifference` here means the
            # admission predicate has a gap, not that this job is ineligible --
            # fail closed with a non-shadow type rather than leak the shadow
            # exception or return a partial `outputs` dict.
            raise UnifiedSliceInvariantError(
                f"unified slice: coded shadow difference {exc.code!r} on an admitted "
                f"table {candidate.table!r}; this indicates an admission-predicate gap, "
                "not a normal execution outcome."
            ) from exc

        # D7: stamp completed-execution evidence ONLY from the successfully-
        # returned, already-validated coordinator result -- never from the
        # pre-execution activation overlay alone (Settled decision 1).
        node_evidence = assemble_node_evidence(
            physical_table.nodes, shadow_result.route_evidence, collector.records
        )

        outputs, boundary_conversion_ms = _source_shaped_outputs(
            candidate,
            config=config,
            registry=registry,
            masked_table=shadow_result.outputs[candidate.table],
            nodes=physical_table.nodes,
            when_selected=when.selected,
        )
        quality_metrics: dict[str, Any] = {}
        _pipeline_finalize.stamp_execution_metrics(
            quality_metrics,
            adapter=adapter,
            resolved_substrate=resolved_substrate,
            fpe_chunk_count=fpe_chunk_count,
            route_chunked=False,
            auto_chunk=auto_chunk,
            chunk_size_rows=chunk_size_rows,
            auto_chunk_threshold_rows=auto_chunk_threshold_rows,
            table_kinds=table_kinds,
            caller_sources={candidate.table: candidate.source},
            execution_plan_decision=execution_plan_decision,
        )
        # Row errors only: validators judge the rendered bytes, so they run in the caller's
        # `_render_and_seal` after declared casting formats these outputs. Post-validation
        # declines the unified slice, so the quarantine keep-mask (second return) is unused.
        outputs, _ = _pipeline_finalize.finalize_quarantine(
            outputs,
            None,
            config=config,
            mask_row_errors=tuple(shadow_result.row_errors),
            quality_metrics=quality_metrics,
        )
        quality_metrics["execution"] = _pipeline_route_exec.execution_telemetry(
            route="full_frame",
            route_reason=route_reason,
            sink=None,
            source_loader=None,
            sources_resident=True,
        )
        quality_metrics[QUALITY_METRICS_KEY] = {
            "activated": True,
            "table": candidate.table,
            "activation_hash": activation.activation_hash,
            "plan_hash": physical_plan.plan_hash,
            "nodes": node_evidence,
        }

        result = ExecutionResult(
            outputs=outputs,
            timings=tuple(collector.records),
            boundary_conversion_ms=boundary_conversion_ms,
            warnings=_typed_warnings(shadow_result.warnings),
            quality_metrics=quality_metrics,
            table_kinds=dict(table_kinds),
            row_errors=_typed_row_errors(shadow_result.row_errors),
        )
        finish_mask(rows_out=len(candidate.source_frame))
        return result
    except (
        UnifiedSliceInvariantError,
        SourceDateUnrepresentableError,
        SourceDateTypeUnsupportedError,
    ):
        raise
    except PoolBuildFailed as failed:
        # Provider code or the cache insert raised. Rerouting would run the
        # provider a second time, so surface the original, as the oracle would.
        # Captured here and raised after the handler: re-raising inside it would
        # make `PoolBuildFailed` the `__context__` of an exception that had none.
        pool_failure = failed.original
    except _REROUTABLE as exc:
        _logger.warning(_REROUTE_LOG, type(exc).__name__, candidate.table)
        return table_decline(RouteDeclineCode.SLICE_RUNTIME_REROUTE, candidate.table)
    # Only the PoolBuildFailed handler falls through to here. A bare `raise` (no
    # `from`) keeps the original's __cause__, __context__ and __suppress_context__.
    if pool_failure is None:  # pragma: no cover - the other handler returns
        raise UnifiedSliceInvariantError(
            SafeText.const("unified slice: fell through without a pool failure")
        )
    raise pool_failure


def _first_mask_table(table_kinds: Mapping[str, str]) -> str:
    return next((name for name, kind in table_kinds.items() if kind == "mask"), "")


def _declared_code(rejection: object) -> RouteDeclineCode:
    """The member for the registered code `declared_route_guard` refused with; `OTHER` for a
    code this lane has no member for."""
    try:
        return RouteDeclineCode(str(rejection))
    except ValueError:
        return RouteDeclineCode.OTHER


def maybe_run_unified_slice(
    *,
    ctx: PipelineRunContext,
    decision: RouteDecision,
    caller_sources: Mapping[str, pa.Table | LazySource],
    pool_cache: PoolCache,
) -> ExecutionResult | RouteDeclineRecord | None:
    """The full_frame executor's single call site for the Task 4.5 unified-slice lane.

    Sits after both routing layers (Layer 1 relationship routing, Layer 2
    auto-chunk), after `resolve_resident_sources`. It takes the typed run context and routing
    decision instead of a 36-keyword block; `caller_sources` (the executor's post-resolution
    mapping) and `pool_cache` (the job's one Faker-pool cache) are route-local to the full_frame
    executor, so they are passed beside the context rather than carried on it.

    Returns `None` when the lane was not on offer: the flag is off or the job has no mask
    table. When it was on offer and the table did not run on it, it returns the
    `RouteDeclineRecord` of the first cause (either admission stage, a refused declared
    contract, or a run-time reroute); the caller runs the oracle and stamps the record under
    `quality_metrics[DECLINE_KEY]`. The slice adds no field to `ExecutionResult` (D7's proof
    lives under `quality_metrics[QUALITY_METRICS_KEY]`, populated only on the
    admitted-and-executed path).
    """
    from decoy_engine.declared_casting._eligibility import declared_route_guard
    from decoy_engine.declared_casting._refusals import note_declined

    # F06: a job whose declared contracts this lane cannot honour declines to the full-frame lane,
    # and the registered refusal is carried to the run's evidence when the lane was on offer.
    declared = declared_route_guard("unified_slice", plan=ctx.plan)
    if not declared.admitted:
        if ctx.has_mask_table and ctx.unified_slice_enabled:
            note_declined("unified_slice", declared)
            return table_decline(
                _declared_code(declared.rejection), _first_mask_table(ctx.table_kinds)
            )
        return None
    # D1: checked before this module reaches for anything under
    # `decoy_engine.execution.physical` -- that package's `__init__.py`
    # imports eagerly, so even a "just import one submodule" reach would
    # pull in the whole seam. Nothing below this line runs for a flag-off
    # caller.
    if not (ctx.has_mask_table and ctx.unified_slice_enabled):
        return None

    # Door 2: the raw resident tables are judged before `cheap_admission` converts any column. A
    # date refusal raises here, outside every handler, and never becomes a decline to the oracle.
    _guards.check_ingest_dates(
        ctx.plan,
        {n: s for n, s in caller_sources.items() if isinstance(s, pa.Table)},
        ctx.registry,
    )
    # `ctx.resolved_substrate` is set once by `run_pipeline`; admission reads it, never re-derives.
    candidate = _admission.cheap_admission(
        route=decision.route,
        route_chunked=decision.route_chunked,
        resolved_substrate=ctx.resolved_substrate,
        sink=ctx.sink,
        source_loader=ctx.source_loader,
        fidelity_report=ctx.fidelity_report,
        post_validation=ctx.post_validation,
        vault_writer=ctx.vault_writer,
        config=ctx.config,
        profile=ctx.profile,
        table_kinds=ctx.table_kinds,
        caller_sources=caller_sources,
        registry=ctx.registry,
    )
    if candidate is None or isinstance(candidate, RouteDeclineRecord):
        return candidate

    return _execute_admitted(
        candidate=candidate,
        config=ctx.config,
        plan=ctx.plan,
        profile=ctx.profile,
        registry=ctx.registry,
        graph=ctx.graph,
        table_kinds=ctx.table_kinds,
        caller_sources=caller_sources,
        execution_mode=ctx.execution_mode,
        fidelity_report=ctx.fidelity_report,
        vault_writer=ctx.vault_writer,
        auto_chunk=ctx.auto_chunk,
        chunk_size_rows=ctx.chunk_size_rows,
        auto_chunk_threshold_rows=ctx.auto_chunk_threshold_rows,
        out_of_core_threshold_rows=ctx.out_of_core_threshold_rows,
        full_frame_reject_rows=ctx.full_frame_reject_rows,
        use_byte_estimate_routing=ctx.use_byte_estimate_routing,
        use_probe_routing=ctx.use_probe_routing,
        fpe_chunk_count=ctx.fpe_chunk_count,
        adapter=ctx.adapter,
        out_of_core_reorder_threshold_rows=ctx.out_of_core_reorder_threshold_rows,
        out_of_core_budget_bytes=ctx.out_of_core_budget_bytes,
        engine_version=ctx.engine_version,
        key_provider=ctx.key_provider,
        route_reason=decision.route_reason,
        resolved_substrate=ctx.resolved_substrate,
        explain_plan=ctx.explain_plan,
        execution_plan_decision=decision.execution_plan_decision,
        pool_cache=pool_cache,
        native_threads=ctx.native_threads,
        chunked_dispatcher_enabled=ctx.chunked_dispatcher_enabled,
        resident_fit=decision.resident_fit,
    )
