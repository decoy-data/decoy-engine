"""The planning half of a run, shared by `run_pipeline` and `explain_pipeline`.

`plan_run` is today's prelude, in today's order, followed by the same open scopes and the same
`decide_route` call a run makes. It yields one `PlannedRun` and keeps every scope open until the
caller's `with` body ends, so a run dispatches inside the secret scope, the progress run scope and
the subset stage exactly as before, and a plan-only caller leaves them all closed on return.
`explain_pipeline` is the plan-only caller: it never reaches an executor and writes no output.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

import pyarrow as pa

from decoy_engine.declared_casting._refusals import collect_refusals
from decoy_engine.execution import _pipeline_context as _ctx
from decoy_engine.execution import _pipeline_finalize
from decoy_engine.execution import _pipeline_route_dispatch as _dispatch
from decoy_engine.execution._planner import (
    FULL_FRAME_REJECT_ROWS_DEFAULT,
    OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT,
)
from decoy_engine.execution._substrate import require_optional_nonempty_str
from decoy_engine.execution._transforms_prepare import prepare_transform_sources
from decoy_engine.execution.chunked._table_ops_route import (
    decide_with_table_ops,
    sink_would_open_the_lane,
)
from decoy_engine.execution.pipeline._memory_notice import (
    consider_route,
    one_record_per_run,
    probe_can_change_due,
)
from decoy_engine.execution.pipeline._native_notice import memory_scope
from decoy_engine.execution.pipeline._route_plan import RoutePlan, initial_route_plan
from decoy_engine.execution.pipeline._run_tuning import RunTuning, tuning_keywords
from decoy_engine.execution.pipeline._stream import admit_stream_request, with_stream_tables
from decoy_engine.execution.pipeline._subset_stage import resolve_subset
from decoy_engine.fileaccess import FileAccess, entry_point
from decoy_engine.profile import LazySource
from decoy_engine.profile._fixed_width_spread import spread_scope
from decoy_engine.progress import ProgressSink, use_progress
from decoy_engine.secret_providers import AdmissionScope

if TYPE_CHECKING:
    from pathlib import Path

    from faker import Faker

    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution._transactional_sink import TransactionalSink
    from decoy_engine.execution.pipeline._subset_stage import SubsetStageScope
    from decoy_engine.keyprovider import KeyProvider
    from decoy_engine.progress import ProgressChannel
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.subset import SubsetRequest

__all__ = ["PlannedRun", "explain_pipeline", "plan_run"]


@dataclass(frozen=True)
class PlannedRun:
    """What dispatch and the final stamp need from the planning half, with its scopes still open."""

    ctx: PipelineRunContext
    decision: RouteDecision
    plan: RoutePlan
    refusals: dict[Any, Any]
    stage: SubsetStageScope
    progress: ProgressChannel
    table_ops: dict[str, str] | None = None  # the lane of a job with table transforms


@contextmanager
@one_record_per_run
def plan_run(
    config: dict[str, Any],
    sources: Mapping[str, pa.Table | LazySource] | None,
    *,
    engine_version: str,
    registry: ProviderRegistry | None,
    derive_key: Any,
    instance_default_locale: str | None,
    vault_writer: Any,
    token_vault_writer: Any,
    fidelity_report: bool,
    post_validation: bool,
    post_validation_skip: list[str] | None,
    post_validation_sample_size: int,
    post_validation_enforce: bool,
    now_iso: str | None,
    execution_mode: str,
    sink: TransactionalSink | None,
    source_loader: Callable[[str], pa.Table] | None,
    source_loader_schemas: Mapping[str, pa.Schema] | None,
    fpe_chunk_count: int,
    explain_plan: bool,
    auto_chunk: bool,
    chunk_size_rows: int,
    auto_chunk_threshold_rows: int,
    native_threads: int | None,
    out_of_core_threshold_rows: int,
    full_frame_reject_rows: int,
    out_of_core_budget_bytes: int | None,
    out_of_core_threads: int | None,
    key_provider: KeyProvider | None,
    out_of_core_reorder_threshold_rows: int | None,
    progress: ProgressSink | None,
    quarantine_runtime: Any,
    _provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    file_access: FileAccess | None,
    quarantine_path: str | None,
    base_dir: str | Path | None,
    subset_request: SubsetRequest | Literal["config", "skip"],
    stream_tables: frozenset[str] | None,
    tuning: RunTuning | None,
    prepare_sources: Callable[..., Any] = prepare_transform_sources,
    deferred_probes: list[str] | None = None,
) -> Iterator[PlannedRun]:
    """Run the prelude, open the run's scopes, decide the route and yield the plan.

    `deferred_probes` is `explain_pipeline`'s own recorder. A run leaves it `None` and measures."""
    tuned = tuning_keywords(tuning)
    _ctx.refuse_vault_with_sink(sink, vault_writer)  # B0, before any config read
    config, stage = resolve_subset(config, subset_request, source_loader)
    detectors = _dispatch.load_post_scan_detectors(config, file_access)
    stream_required = execution_mode == "stream"
    execution_mode = "auto" if stream_required else execution_mode
    require_optional_nonempty_str("quarantine_path", quarantine_path)
    admit_stream_request(config, stream_required=stream_required, stream_tables=stream_tables)
    # MG-5: a `tokenize` job's token vault reaches only the full-frame adapter, so under `auto`
    # it forces full-frame and disables auto-chunk; an explicit execution_mode is left alone.
    if token_vault_writer is not None and execution_mode == "auto":
        execution_mode = "full_frame"
        auto_chunk = False
    with (
        AdmissionScope() as secret_scope,
        use_progress(progress) as channel,
        channel.run_scope(),
        spread_scope(),
        stage,
    ):
        with channel.phase("resolve"):
            ctx = _ctx.build_run_context(
                config,
                sources,
                engine_version=engine_version,
                registry=registry,
                derive_key=derive_key,
                instance_default_locale=instance_default_locale,
                vault_writer=vault_writer,
                token_vault_writer=token_vault_writer,
                fidelity_report=fidelity_report,
                post_validation=post_validation,
                post_validation_skip=post_validation_skip,
                post_validation_sample_size=post_validation_sample_size,
                post_validation_enforce=post_validation_enforce,
                now_iso=now_iso,
                execution_mode=execution_mode,
                stream_required=stream_required,
                sink=sink,
                source_loader=source_loader,
                source_loader_schemas=source_loader_schemas,
                fpe_chunk_count=fpe_chunk_count,
                explain_plan=explain_plan,
                auto_chunk=auto_chunk,
                chunk_size_rows=chunk_size_rows,
                auto_chunk_threshold_rows=auto_chunk_threshold_rows,
                native_threads=native_threads,
                out_of_core_threshold_rows=out_of_core_threshold_rows,
                full_frame_reject_rows=full_frame_reject_rows,
                out_of_core_budget_bytes=out_of_core_budget_bytes,
                out_of_core_threads=out_of_core_threads,
                key_provider=key_provider,
                out_of_core_reorder_threshold_rows=out_of_core_reorder_threshold_rows,
                provider_snapshot=_provider_snapshot,
                prepare_sources=prepare_sources,
                quarantine_runtime=quarantine_runtime,
                secret_scope=secret_scope,
                base_dir=base_dir,
                subset_stage=stage,
                stream_tables=stream_tables,
                deferred_probes=deferred_probes,
                **tuned,
            )
        ctx = with_stream_tables(
            _ctx.with_quarantine_path(ctx, quarantine_path, base_dir), stream_tables
        )
        ctx = _dispatch.with_post_scan_detectors(ctx, detectors)
        with collect_refusals() as refusals, memory_scope(key_provider):
            ctx, decision, ops = decide_with_table_ops(ctx, _ctx.decide_route)
            decision = consider_route(ctx, decision, sink_lane=sink_would_open_the_lane(ctx))
            route = initial_route_plan(ctx, decision)
            yield PlannedRun(ctx, decision, route, refusals, stage, channel, ops)


@entry_point
def explain_pipeline(
    config: dict[str, Any],
    sources: Mapping[str, pa.Table | LazySource] | None = None,
    *,
    engine_version: str,
    registry: ProviderRegistry | None = None,
    derive_key: Any = None,
    instance_default_locale: str | None = None,
    vault_writer: Any = None,
    token_vault_writer: Any = None,
    fidelity_report: bool = False,
    post_validation: bool = False,
    post_validation_skip: list[str] | None = None,
    post_validation_sample_size: int = 100,
    post_validation_enforce: bool = False,
    now_iso: str | None = None,
    execution_mode: Literal["auto", "stream", "sequential", "full_frame", "out_of_core"] = "auto",
    sink: TransactionalSink | None = None,
    source_loader: Callable[[str], pa.Table] | None = None,
    source_loader_schemas: Mapping[str, pa.Schema] | None = None,
    fpe_chunk_count: int = _pipeline_finalize.FPE_CHUNK_COUNT_DEFAULT,
    explain_plan: bool = False,
    auto_chunk: bool = _pipeline_finalize.AUTO_CHUNK_DEFAULT,
    chunk_size_rows: int = _pipeline_finalize.CHUNK_SIZE_ROWS_DEFAULT,
    auto_chunk_threshold_rows: int = _pipeline_finalize.AUTO_CHUNK_THRESHOLD_DEFAULT,
    native_threads: int | None = None,
    out_of_core_threshold_rows: int = OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT,
    full_frame_reject_rows: int = FULL_FRAME_REJECT_ROWS_DEFAULT,
    out_of_core_budget_bytes: int | None = None,
    out_of_core_threads: int | None = None,
    key_provider: KeyProvider | None = None,
    out_of_core_reorder_threshold_rows: int | None = None,
    progress: ProgressSink | None = None,
    quarantine_runtime: Any = None,
    _provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    file_access: FileAccess | None = None,
    quarantine_path: str | None = None,
    base_dir: str | Path | None = None,
    subset_request: SubsetRequest | Literal["config", "skip"] = "config",
    stream_tables: frozenset[str] | None = None,
    tuning: RunTuning | None = None,
) -> RoutePlan:
    """Experimental: plan a run without executing it, returning the `RoutePlan` a run starts from.

    Takes the parameters of `run_pipeline` and plans through the same code, so a refusal the run
    raises before dispatch is raised here too. It never calls an executor, never starts a memory
    probe and writes no output. A `sink` is read for routing only (its kind decides the stream and
    resident routes); pass a stand-in of the kind the run would pass. Plan-only reads source
    footers and profiles as a run does, and a subset job runs its subset stage first.

    `probe_required` is true when a run with the same inputs would attempt a memory measurement
    at some point in this plan, so the plan can differ from the route that run takes. A job whose
    only chance of admission is that measurement gets a provisional `full_frame` plan. It carries
    the reason that explains the bounded routes (for example `fidelity_report_requested` or
    `cross_table_cycle`), not `probe_recovered_full_frame`: that reason needs a real measured fit.
    A plan never authorizes a run. Each run decides for itself, measuring wherever it may. Routes
    decided without a measurement match the run exactly. A job with table transforms that may
    stream is one more such case: `probe_required` is true and `rejections["table_ops"]` says why.
    """
    arguments = dict(locals())  # taken first: it is the whole parameter list, nothing else
    needed: list[str] = []  # this call's own recorder; a run never sees it
    with plan_run(**arguments, deferred_probes=needed) as planned:
        found = planned.plan
        # The lane holds less than the whole table, so a run that streams may owe no notice.
        lane_open = (planned.table_ops or {}).get("reason") == "plan_only"
        if lane_open:
            why = {"table_ops": "decided after the transforms read their columns"}
            found = replace(found, rejections={**found.rejections, **why})
        return replace(
            found,
            probe_required=bool(needed),
            memory_notice_provisional=found.memory_notice_provisional
            or lane_open  # the run prices the lane it takes, which may be more or less
            or (bool(needed) and probe_can_change_due()),
        )
