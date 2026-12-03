"""The resolve and route phases of `run_pipeline`, as a typed carrier.

The resolve phase ends in one frozen `PipelineRunContext`, the route phase in one frozen
`RouteDecision`, and every layer-1 route executor takes `(ctx, decision)`.

Phases (each frozen at its own phase boundary):

1. `build_run_context` validates the knobs, selects the adapter, profiles, compiles the plan,
   resolves the keyed-mask secret, builds the relationship graph and prepares engine-owned
   table transforms, in the old inline order, so a bad input raises the same error first.
2. `decide_route` calls the frozen routing helpers and the out-of-core decline check, in the
   old order. It decides; it executes nothing.
3. Executors build their own route-local state. `resident_sources` and the `PoolCache` are
   full_frame-only and are created inside the full_frame executor, never here, so a bounded
   route can still return or reject before any source is materialized.

Freezing is shallow: field bindings cannot change, but the source mappings, sink, registry
and caches keep whatever mutability the code relied on. The context carries RESOLVED values
under the plain names (the raw arguments are not kept), so no executor can reach for the
unresolved form by mistake.

`classify_table_kinds` lives in `decoy_engine.config`; it is re-exported here and by `_pipeline`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine.config import classify_table_kinds
from decoy_engine.execution import _guards, _pipeline_auto_chunk, _pipeline_routing
from decoy_engine.execution._chunked_output_sink import OutputPublish
from decoy_engine.execution._errors import vault_requires_resident_output
from decoy_engine.execution._transforms_admission import out_of_core_declined, routing_profile
from decoy_engine.execution._transforms_gate import reject_any_per_table_transforms
from decoy_engine.execution.pipeline._host import ThreadSource, native_threads_for_run
from decoy_engine.execution.pipeline._lazy_input import read_resident_fallback
from decoy_engine.execution.pipeline._resident_fit import store_resident_fit
from decoy_engine.execution.pipeline._route_decision import decide_split
from decoy_engine.execution.pipeline._routing_facts import RoutingFacts, build_routing_facts
from decoy_engine.fileaccess import config_relative
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from pathlib import Path

    from faker import Faker

    from decoy_engine.execution._adapter import ExecutionAdapter
    from decoy_engine.execution._mixed_static import MixedStaticPlan
    from decoy_engine.execution._output_projection import UnconfiguredColumnPolicy
    from decoy_engine.execution._pipeline_multi_table import MultiTableSplit
    from decoy_engine.execution._planner import ExecutionPlan
    from decoy_engine.execution._transactional_sink import TransactionalSink
    from decoy_engine.execution._transforms_prepare import PreparedSources
    from decoy_engine.execution.pipeline._resident_fit import ResidentFit
    from decoy_engine.execution.pipeline._stream import StreamVerdict
    from decoy_engine.execution.pipeline._subset_stage import SubsetStageScope
    from decoy_engine.keyprovider import KeyProvider
    from decoy_engine.plan._types import Plan
    from decoy_engine.plan.column_access import TableWrites
    from decoy_engine.profile._types import Profile
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.relationships import RelationshipGraph
    from decoy_engine.secret_providers import AdmissionScope

__all__ = [
    "PipelineRunContext",
    "RouteDecision",
    "build_run_context",
    "classify_table_kinds",
    "decide_route",
]


@dataclass(frozen=True)
class PipelineRunContext:
    """Everything resolved before routing. `registry` and `key_provider` are the RESOLVED ones."""

    config: dict[str, Any]
    engine_version: str
    # Resolved run state.
    plan: Plan
    profile: Profile
    graph: RelationshipGraph
    writes: dict[str, TableWrites]  # the writer query over `graph` and `registry`
    namespace_registry: Any
    registry: ProviderRegistry
    key_provider: KeyProvider | None
    adapter: ExecutionAdapter
    publish: OutputPublish
    # Post-transform-preparation sources: what routing priced and every route reads.
    caller_sources: dict[str, pa.Table | LazySource]
    prepared: PreparedSources
    table_kinds: dict[str, str]
    has_mask_table: bool
    has_generate_table: bool
    projection_policy: UnconfiguredColumnPolicy
    generate_output_tables: frozenset[str]
    # Caller handles.
    sink: TransactionalSink | None
    source_loader: Callable[[str], pa.Table] | None
    # The declared schema of each `source_loader` table, which routing types FK keys from.
    source_loader_schemas: Mapping[str, pa.Schema] | None
    vault_writer: Any
    # MG-5: platform-injected token vault for the `tokenize` strategy. Threaded only to the
    # full-frame adapter (run_pipeline forces full-frame for a tokenize job); else None.
    token_vault_writer: Any
    derive_key: Any
    instance_default_locale: str | None
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None
    # Knobs. `execution_mode="stream"` was translated to "auto" at the entry; `stream_required`
    # is the one place the requirement survives (read by `decide_route` only).
    execution_mode: str
    stream_required: bool
    resolved_substrate: str
    fpe_chunk_count: int
    explain_plan: bool
    auto_chunk: bool
    chunk_size_rows: int
    auto_chunk_threshold_rows: int
    native_threads: int
    native_threads_source: ThreadSource
    chunked_dispatcher_enabled: bool
    multi_table_dispatch_enabled: bool
    out_of_core_threshold_rows: int
    full_frame_reject_rows: int
    out_of_core_budget_bytes: int | None
    use_byte_estimate_routing: bool
    use_probe_routing: bool
    out_of_core_reorder_threshold_rows: int | None
    unified_slice_enabled: bool
    fidelity_report: bool
    post_validation: bool
    post_validation_skip: list[str]
    post_validation_sample_size: int
    post_validation_enforce: bool
    now_iso: str | None
    # F06: the resolved protected-quarantine runtime (sink + owner); None unless supplied.
    quarantine_runtime: Any = None
    out_of_core_threads: int | None = None
    post_scan_detectors: Any = field(default=None, repr=False, compare=False)  # never printed


@dataclass(frozen=True)
class RouteDecision:
    """The two routing layers' verdicts plus the out-of-core decline, computed once."""

    route: str
    route_reason: str
    execution_plan_decision: ExecutionPlan | None
    route_chunked: bool
    keep_lazy: Mapping[str, Any]
    ooc_declined: str | None
    # The statically admitted mixed job when `route == "mixed"` (`_mixed_static`).
    mixed: MixedStaticPlan | None = None
    # Set only for a run that requires streaming and takes the chunked lane.
    stream: StreamVerdict | None = None
    # The B7 per-table split the full-frame executor runs, decided here so one decision serves
    # the executor and anything that prices the run; `None` leaves the job whole.
    split: MultiTableSplit | None = None
    # Set only by `store_resident_fit` for a no-FK job the full-frame route holds whole.
    resident_fit: ResidentFit | None = None


def refuse_vault_with_sink(sink: Any, vault_writer: Any) -> None:
    """B0 (B-6 D1): the sink commits output inside the run; the vault could only follow it."""
    if sink is not None and vault_writer is not None:
        raise vault_requires_resident_output()


def build_run_context(
    config: dict[str, Any],
    sources: Mapping[str, pa.Table | LazySource] | None,
    *,
    engine_version: str,
    registry: ProviderRegistry | None,
    derive_key: Any,
    instance_default_locale: str | None,
    vault_writer: Any,
    token_vault_writer: Any = None,
    fidelity_report: bool,
    post_validation: bool,
    post_validation_skip: list[str] | None,
    post_validation_sample_size: int,
    post_validation_enforce: bool,
    now_iso: str | None,
    execution_mode: str,
    stream_required: bool = False,
    sink: TransactionalSink | None,
    source_loader: Callable[[str], pa.Table] | None,
    source_loader_schemas: Mapping[str, pa.Schema] | None = None,
    fpe_chunk_count: int,
    explain_plan: bool,
    auto_chunk: bool,
    chunk_size_rows: int,
    auto_chunk_threshold_rows: int,
    native_threads: int | None,
    chunked_dispatcher_enabled: bool,
    multi_table_dispatch_enabled: bool,
    out_of_core_threshold_rows: int,
    full_frame_reject_rows: int,
    out_of_core_budget_bytes: int | None,
    use_byte_estimate_routing: bool,
    use_probe_routing: bool,
    key_provider: KeyProvider | None,
    out_of_core_reorder_threshold_rows: int | None,
    unified_slice_enabled: bool,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    prepare_sources: Callable[..., PreparedSources],
    secret_scope: AdmissionScope,
    quarantine_runtime: Any = None,
    out_of_core_threads: int | None = None,
    base_dir: str | Path | None = None,
    subset_stage: SubsetStageScope | None = None,
    resident_fallback: bool = False,
) -> PipelineRunContext:
    """Resolve and validate every run input, in the order the inline code did.

    `prepare_sources` is `_transforms_prepare.prepare_transform_sources`, handed in by
    `run_pipeline` so the call resolves through `_pipeline`'s module namespace at run time.
    Existing tests count its calls by patching `_pipeline.prepare_transform_sources`.
    """
    from decoy_engine.declared_casting._eligibility import preflight_declared_casting
    from decoy_engine.execution._output_projection import resolve_unconfigured_column_policy
    from decoy_engine.execution._substrate import (
        SUBSTRATE,
        require_bool,
        require_positive_int,
        select_execution_adapter,
    )
    from decoy_engine.execution.out_of_core._route_policy import resolve_reorder_threshold_rows
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.secret_providers import admit_mask_key, assert_plan_requirements_admitted

    # F06 preflight: config-only, so a bad declared contract, an incapable explicit route or a
    # missing protected-quarantine store is refused before the source is profiled or read.
    declared_plan = compile_declared_casting_contract(config)
    if declared_plan is not None:
        preflight_declared_casting(
            declared_plan,
            config,
            execution_mode=execution_mode,
            quarantine_runtime=quarantine_runtime,
        )

    # Adapter selection runs up front, before any profiling or plan compilation, so an invalid
    # substrate or count knob fails at submit time with a typed error. Construction is cheap and
    # side-effect free for both adapters, so pure-generate jobs (which never use it) lose nothing.
    resolved_substrate = SUBSTRATE
    adapter = select_execution_adapter(fpe_chunk_count=fpe_chunk_count)
    # Auto-chunk knobs share the substrate knobs' fail-early contract.
    require_bool("auto_chunk", auto_chunk)
    require_positive_int("chunk_size_rows", chunk_size_rows)
    require_positive_int("auto_chunk_threshold_rows", auto_chunk_threshold_rows)
    lane_threads = 1 if native_threads is None else native_threads
    _pipeline_auto_chunk.require_lane_knobs(lane_threads, chunked_dispatcher_enabled)
    threads = native_threads_for_run(native_threads)
    publish = OutputPublish(sink, post_validation)  # B6a
    require_bool("multi_table_dispatch_enabled", multi_table_dispatch_enabled)
    # SC2 out-of-core routing thresholds share the same fail-early contract.
    require_positive_int("out_of_core_threshold_rows", out_of_core_threshold_rows)
    require_positive_int("full_frame_reject_rows", full_frame_reject_rows)
    if out_of_core_budget_bytes is not None:
        require_positive_int("out_of_core_budget_bytes", out_of_core_budget_bytes)
    if out_of_core_threads is not None:
        require_positive_int("out_of_core_threads", out_of_core_threads)
    require_bool("use_byte_estimate_routing", use_byte_estimate_routing)
    require_bool("use_probe_routing", use_probe_routing)
    # A caller's `False` and a test override each turn a flag off; both default on.
    use_byte_estimate_routing = (
        use_byte_estimate_routing and _pipeline_routing.USE_BYTE_ESTIMATE_ROUTING
    )
    use_probe_routing = use_probe_routing and _pipeline_routing.USE_PROBE_ROUTING
    require_bool("unified_slice_enabled", unified_slice_enabled)
    # A1 post-validation knobs share the substrate knobs' fail-early contract.
    require_bool("post_validation", post_validation)
    require_bool("post_validation_enforce", post_validation_enforce)
    require_positive_int("post_validation_sample_size", post_validation_sample_size)
    resolve_reorder_threshold_rows(out_of_core_reorder_threshold_rows)
    if execution_mode == "out_of_core":
        # Config-only, so nothing is profiled or read before the refusal.
        reject_any_per_table_transforms(config, route="execution_mode='out_of_core'")
    if token_vault_writer is not None:
        # B-6 D2: a token vault without a derivation scope predates vault-scoped tokens; refuse
        # it before any source is profiled or read.
        from decoy_engine.execution._strategies._tokenize import require_derivation_scope

        require_derivation_scope(token_vault_writer)

    # Required strategy settings (a namespace, a date_shift format) are config-only too: after the
    # vault refusal and before the source is read, a missing one is refused as `compile_plan` does.
    from decoy_engine.contracts.column_shape import source_facts_of as facts_of_tables
    from decoy_engine.plan.checks import check_required_strategy_settings

    check_required_strategy_settings(
        config, sources=facts_of_tables(sources, source_loader_schemas)
    )

    # None-normalize the skip list here (a mutable [] default would be shared across calls).
    skip = list(post_validation_skip) if post_validation_skip else []

    resolved_registry = registry if registry is not None else get_default_registry()
    caller_sources: dict[str, pa.Table | LazySource] = dict(sources) if sources else {}

    table_kinds = classify_table_kinds(config)
    has_mask_table = any(kind == "mask" for kind in table_kinds.values())
    has_generate_table = any(kind == "generate" for kind in table_kinds.values())

    # DE-03: resolve the output-projection policy once; generate-kind tables ride through the
    # mask adapter as echoed sources, exempt (declared by their generate config, not the plan).
    projection_policy = resolve_unconfigured_column_policy(config)
    generate_output_tables = frozenset(
        name for name, kind in table_kinds.items() if kind == "generate"
    )

    # F13: admit the keyed-mask secret from configuration alone BEFORE any source is read, so a
    # missing, inaccessible, expired or invalid secret fails closed while the source is untouched.
    # A programmatic `key_provider` wins over `global_settings.mask_secret_ref`; there is no
    # `job_seed` fallback for keyed work. `run_pipeline` closes `secret_scope` on every exit.
    from decoy_engine.keyprovider import mask_key_from_provider

    admitted = secret_scope.adopt(admit_mask_key(config, key_provider=key_provider))

    if (source_loader is None) != (source_loader_schemas is None):
        raise ValueError("run_pipeline: source_loader and source_loader_schemas go together.")

    def facts_of(
        run_sources: Mapping[str, pa.Table | LazySource], stage: SubsetStageScope | None
    ) -> RoutingFacts:
        return build_routing_facts(
            config,
            run_sources,
            registry=resolved_registry,
            source_loader_schemas=source_loader_schemas,
            engine_version=engine_version,
            base_dir=base_dir,
            instance_default_locale=instance_default_locale,
            subset_stage=stage,
        )

    facts = facts_of(caller_sources, subset_stage)
    if resident_fallback and execution_mode == "auto" and not stream_required:
        # After every config-only check and key admission above, so a refusal never follows a
        # whole read. It reads the run's own post-subset sources, so only the kept rows load.
        facts = read_resident_fallback(
            config,
            facts,
            rebuild=None if subset_stage is not None and subset_stage.active else facts_of,
            engine_version=engine_version,
            base_dir=base_dir,
            instance_default_locale=instance_default_locale,
            fidelity_report=fidelity_report,
            post_validation=post_validation,
            vault_writer=vault_writer,
            sink=sink,
            registry=resolved_registry,
            source_loader_schemas=source_loader_schemas,
        )
    declared, profile, plan = facts.declared, facts.profile, facts.plan
    caller_sources = facts.caller_sources
    if source_loader is not None and source_loader_schemas is not None:
        source_loader = declared.checked_loader(source_loader, source_loader_schemas)
    source_loader = _guards.refusing_source_loader(source_loader, plan, resolved_registry)
    if declared_plan is not None and declared_plan.quarantine is not None:
        # A sibling parse failure can remove the row containing an invalid source date.
        # Check those tables before a route casts or stages them.
        cast_tables = {column.table for column in declared_plan.columns}
        _guards.check_ingest_dates(
            plan,
            {name: src for name, src in caller_sources.items() if name in cast_tables},
            resolved_registry,
        )

    _guards.refuse_dropped_declared_tables(
        table_kinds,
        plan,
        {*caller_sources, *(source_loader_schemas or {}), *(config.get("sources") or {})},
    )
    # Late defense in depth: the compiled plan may not need more than admission covered.
    assert_plan_requirements_admitted(plan, admitted)
    resolved_key_provider = admitted.key_provider
    # DE-02: the token vault holds reversible plaintext PII and must be encrypted under the SAME
    # resolved mask key as the run. Fail closed (shared guard) if a caller-supplied vault writer
    # is keyed differently, or is not the standard VaultWriter contract.
    if vault_writer is not None:
        from decoy_engine.vault import assert_vault_writer_keyed

        assert_vault_writer_keyed(
            vault_writer,
            mask_key_from_provider(resolved_key_provider, plan.seed_envelope.job_seed),
        )

    graph = facts.graph

    # Resident transform-bearing tables are transformed once, here (after their raw dates are
    # judged), so routing prices the data that will run; `caller_sources` no longer holds the raw ones.
    prepared = prepare_sources(
        config,
        caller_sources,
        declared=declared,
        profile=profile,
        graph=graph,
        execution_mode=execution_mode,
        has_generate_table=has_generate_table,
        has_mask_table=has_mask_table,
        sink=sink,
        fidelity_report=fidelity_report,
        vault_writer=vault_writer,
        post_validation=post_validation,
        resolved_substrate=resolved_substrate,
    )
    return PipelineRunContext(
        config=config,
        engine_version=engine_version,
        plan=plan,
        profile=profile,
        graph=graph,
        writes=facts.writes(config, resolved_registry),
        namespace_registry=facts.namespace_registry,
        registry=resolved_registry,
        key_provider=resolved_key_provider,
        adapter=adapter,
        publish=publish,
        caller_sources=prepared.sources,
        prepared=prepared,
        table_kinds=table_kinds,
        has_mask_table=has_mask_table,
        has_generate_table=has_generate_table,
        projection_policy=projection_policy,
        generate_output_tables=generate_output_tables,
        sink=sink,
        source_loader=source_loader,
        source_loader_schemas=source_loader_schemas,
        vault_writer=vault_writer,
        token_vault_writer=token_vault_writer,
        derive_key=derive_key,
        instance_default_locale=instance_default_locale,
        provider_snapshot=provider_snapshot,
        execution_mode=execution_mode,
        stream_required=stream_required,
        resolved_substrate=resolved_substrate,
        fpe_chunk_count=fpe_chunk_count,
        explain_plan=explain_plan,
        auto_chunk=auto_chunk,
        chunk_size_rows=chunk_size_rows,
        auto_chunk_threshold_rows=auto_chunk_threshold_rows,
        native_threads=threads.count,
        native_threads_source=threads.source,
        chunked_dispatcher_enabled=chunked_dispatcher_enabled,
        multi_table_dispatch_enabled=multi_table_dispatch_enabled,
        out_of_core_threshold_rows=out_of_core_threshold_rows,
        full_frame_reject_rows=full_frame_reject_rows,
        out_of_core_budget_bytes=out_of_core_budget_bytes,
        out_of_core_threads=out_of_core_threads,
        use_byte_estimate_routing=use_byte_estimate_routing,
        use_probe_routing=use_probe_routing,
        out_of_core_reorder_threshold_rows=out_of_core_reorder_threshold_rows,
        unified_slice_enabled=unified_slice_enabled,
        fidelity_report=fidelity_report,
        post_validation=post_validation,
        post_validation_skip=skip,
        post_validation_sample_size=post_validation_sample_size,
        post_validation_enforce=post_validation_enforce,
        now_iso=now_iso,
        quarantine_runtime=quarantine_runtime,
    )


def with_quarantine_path(
    ctx: PipelineRunContext, path: str | None, base_dir: str | Path | None = None
) -> PipelineRunContext:
    """`ctx` with `quarantine.output_path` replaced in a copy of its config.

    A caller's `path` wins and is used as given. Without one, a relative YAML path resolves
    against `base_dir` (`fileaccess.config_relative`); with neither, the context is unchanged.

    Called after the plan, and so its config hash, was built from the caller's config: the hash
    and the caller's dict are untouched. Every route reads `ctx.config`, so none needs its own
    override. Without a path or a `quarantine` block the context is returned as is.
    """
    quarantine = ctx.config.get("quarantine")
    if not isinstance(quarantine, dict):
        return ctx
    if path is None:
        declared = quarantine.get("output_path")
        if base_dir is None or not isinstance(declared, str) or not declared:
            return ctx
        path = config_relative(declared, base_dir)
        if path == declared:
            return ctx
    effective = {**ctx.config, "quarantine": {**quarantine, "output_path": path}}
    return replace(ctx, config=effective)


def decide_route(ctx: PipelineRunContext) -> RouteDecision:
    """Routing layer 1 (S2 + SC2), layer 2 (S3 auto-chunk) and the out-of-core decline check.

    Layer 1: relationship-bearing pure-mask jobs take a bounded-memory route (out-of-core when
    large + compatible, else sequential); a large FK job no bounded route can take is rejected
    before read. The SC2 admission + size signals are inert off the relationship+mask shape, so
    non-FK jobs keep the pre-SC2 routing. The size signal comes from the (SC7a bounded) profile
    metadata, so the gates fire on the lazy `source_loader` path too (SC7b).

    Layer 2 classification is computed before any layer-1 early return so `explain_plan`
    surfaces it on every route. `keep_lazy` is the B6b footer snapshot of lazy candidates. A
    no-FK job left on the full-frame route is priced last, by `store_resident_fit`.
    """
    if ctx.stream_required:
        from decoy_engine.execution.pipeline import _stream

        return _stream.decide_stream_route(ctx, decide_route)
    mixed = _mixed_static_plan(ctx)
    route, route_reason = _pipeline_routing.resolve_execution_route(
        routing_profile(ctx.profile, ctx.caller_sources, ctx.prepared.prepared),
        plan=ctx.plan,
        registry=ctx.registry,
        graph=ctx.graph,
        caller_sources=ctx.caller_sources,
        table_kinds=ctx.table_kinds,
        has_mask_table=ctx.has_mask_table,
        has_generate_table=ctx.has_generate_table,
        sink=ctx.sink,
        fidelity_report=ctx.fidelity_report,
        post_validation=ctx.post_validation,
        vault_writer=ctx.vault_writer,
        execution_mode=ctx.execution_mode,
        resolved_substrate=ctx.resolved_substrate,
        out_of_core_threshold_rows=ctx.out_of_core_threshold_rows,
        full_frame_reject_rows=ctx.full_frame_reject_rows,
        out_of_core_budget_bytes=ctx.out_of_core_budget_bytes,
        use_byte_estimate_routing=ctx.use_byte_estimate_routing,
        use_probe_routing=ctx.use_probe_routing,
        config=ctx.config,
        engine_version=ctx.engine_version,
        prepared_tables=ctx.prepared.prepared,
        mixed_admitted=mixed is not None,
        source_loader_schemas=ctx.source_loader_schemas,
    )
    execution_plan_decision, route_chunked, keep_lazy = _pipeline_routing.decide_chunk_route(
        ctx.config,
        plan=ctx.plan,
        registry=ctx.registry,
        graph=ctx.graph,
        substrate=ctx.resolved_substrate,
        caller_sources=ctx.caller_sources,
        auto_chunk_threshold_rows=ctx.auto_chunk_threshold_rows,
        explain_plan=ctx.explain_plan,
        auto_chunk=ctx.auto_chunk,
        has_mask_table=ctx.has_mask_table,
        table_kinds=ctx.table_kinds,
        prepared_tables=ctx.prepared.prepared,
        dispatcher_enabled=ctx.chunked_dispatcher_enabled,
    )
    ooc_declined = out_of_core_declined(
        ctx.config,
        plan=ctx.plan,
        registry=ctx.registry,
        graph=ctx.graph,
        profile=ctx.profile,
        table_kinds=ctx.table_kinds,
        execution_mode=ctx.execution_mode,
    )
    decision = RouteDecision(
        route=route,
        route_reason=route_reason,
        execution_plan_decision=execution_plan_decision,
        route_chunked=route_chunked,
        keep_lazy=keep_lazy,
        ooc_declined=ooc_declined,
        mixed=mixed if route == "mixed" else None,
        split=decide_split(ctx, route, route_chunked, keep_lazy),
    )
    return store_resident_fit(ctx, decision)


def _mixed_static_plan(ctx: PipelineRunContext) -> MixedStaticPlan | None:
    """The production mixed route's static (pre-generation) admission. Only an `auto`
    run of a job with both generate and mask tables is ever offered it: a forced mode
    keeps the existing behaviour (`full_frame` runs the oracle, the others reject)."""
    if not (ctx.has_generate_table and ctx.has_mask_table and ctx.execution_mode == "auto"):
        return None
    from decoy_engine.execution._mixed_static import admit_mixed_static

    admitted, _reason = admit_mixed_static(
        ctx.config,
        plan=ctx.plan,
        registry=ctx.registry,
        graph=ctx.graph,
        table_kinds=ctx.table_kinds,
        caller_sources=ctx.caller_sources,
        resolved_substrate=ctx.resolved_substrate,
        fidelity_report=ctx.fidelity_report,
        post_validation=ctx.post_validation,
        vault_writer=ctx.vault_writer,
        auto_chunk=ctx.auto_chunk,
        auto_chunk_threshold_rows=ctx.auto_chunk_threshold_rows,
        chunked_dispatcher_enabled=ctx.chunked_dispatcher_enabled,
    )
    return admitted
