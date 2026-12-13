"""FC-1 (2026-06-02) unified pipeline entry: mixed mask + generate.

The single load-bearing function this module exposes is `run_pipeline`.
It is the V2 spine the platform job runner + the CLI both call when
the operator submits a `PipelineConfig` that may declare BOTH mask-kind
tables (with `columns:`) AND generate-kind tables (with
`generate_columns:` + `row_count:`) in a single config.

Sequencing contract (PO directive 2026-06-01 + FC-1 spec):

  1. Validate-by-precondition: the caller has already run
     `PipelineConfig.model_validate(raw).model_dump()` and is handing in
     the resulting dict; this entry does not re-validate.
  2. `profile_source(config)` runs over the declared `sources:` block.
     Pure-generate configs (empty `sources:`) get a zero-table Profile.
  3. `compile_plan(config, profile, decoy_engine_version=...)` produces
     the frozen Plan that covers every table in `tables:`. The compiler
     already handles per-table-kind (S6-ENG-1 wired generate into the
     plan compile path).
  4. `build_namespace_registry` + `check_orphan_fk_policy_completeness`
     + `build_relationship_graph` run as usual; the FK graph spans both
     kinds (a generate table can be referenced by a mask child and
     vice versa post-FC-1).
  5. Decide the execution route (`_pipeline_routing.decide_execution_route`):
     a relationship-bearing pure-mask job takes the bounded-memory
     sequential path (early return); everything else continues below.
  6. Split `tables:` into generate-kind (have `generate_columns`) and
     mask-kind (have `columns`). Call `generate_tables(plan, ...)` FIRST
     (Plan-only, guide 4.8/9) so generate outputs exist as Arrow tables.
  7. Merge generate outputs into the `sources` dict the mask adapter
     reads. A mask table whose FK parent is a generate table reads the
     generate output as if it were a source: the generate-side value
     IS the FK pool for the mask side.
  8. Call the selected execution adapter (`select_execution_adapter`;
     default `substrate="pandas"`) to mask the mask-kind tables, unless
     the job auto-routes to the chunked lane (`decide_chunk_route`, then
     `_pipeline_auto_chunk`). The plan only carries mask-table seeds;
     generate tables are not re-traversed.
  9. Build one `ExecutionResult` whose `outputs` covers every output
     table (generate + mask) and whose `table_kinds` dict carries the
     per-table kind for the manifest stamping at F3 / platform side.

Per-table evidence-kind stamping (PO D1 sub-decision 2026-06-01,
RESOLVED per-table): the unified ExecutionResult carries `table_kinds:
dict[str, "mask" | "generate"]` so `update_finished_manifest` writes
`kind="mask"` or `kind="generate"` per table in one manifest.

Out of scope for FC-1 (deferred to V2.1):

- Generate child to mask parent FK direction. The mask parent has a
  finite pre-existing pool; resolving generate children against it
  crosses the generate `reference` generator into the mask substrate.
  REJECTED at schema validation post-2026-06-02 (engine FC-1 QA
  review Finding 2): `_reference_graph_valid` raises at submit time
  when a generate column's `reference_table` points at a mask-kind
  parent. Operators see a clear "deferred to V2.1" error up front
  instead of a hung job at runtime.
- Caller-chosen substrates. Pandas is the only masking adapter (the parity
  oracle); native kernels are route-chosen, never caller-chosen. The adapter
  seam is retained as the single construction point.
- Per-node preview on mixed configs. Covered by F5 at the platform
  layer (`run_v2_pipeline_preview`).

Execution routing (S2 relationship routing + S3 auto-chunk routing) is
documented in full on `_pipeline_routing` -- that module owns the
decision logic; this module only calls it in the fixed order the module
docstring describes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Literal

import pyarrow as pa

from decoy_engine._run_threads import run_native_threads
from decoy_engine.declared_casting._refusals import collect_refusals
from decoy_engine.execution import _pipeline_context as _ctx
from decoy_engine.execution import _pipeline_finalize
from decoy_engine.execution import _pipeline_route_dispatch as _dispatch
from decoy_engine.execution._adapter import ExecutionResult
from decoy_engine.execution._pipeline_context import classify_table_kinds
from decoy_engine.execution._planner import (
    FULL_FRAME_REJECT_ROWS_DEFAULT,
    OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT,
)
from decoy_engine.execution._substrate import require_optional_nonempty_str
from decoy_engine.execution._transforms_prepare import prepare_transform_sources
from decoy_engine.execution.pipeline._native_notice import with_native_notice
from decoy_engine.execution.pipeline._run_tuning import RunTuning, resolve_run_tuning
from decoy_engine.execution.pipeline._stream import admit_stream_request, with_stream_tables
from decoy_engine.execution.pipeline._subset_stage import resolve_subset
from decoy_engine.fileaccess import FileAccess, entry_point
from decoy_engine.profile._readers import LazySource
from decoy_engine.progress import ProgressSink, use_progress
from decoy_engine.secret_providers import AdmissionScope

if TYPE_CHECKING:
    from pathlib import Path

    from faker import Faker

    from decoy_engine.execution._transactional_sink import TransactionalSink
    from decoy_engine.keyprovider import KeyProvider
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.subset import SubsetRequest


__all__ = ["classify_table_kinds", "run_pipeline"]

# Knob defaults live on `_pipeline_finalize`; the SC2 thresholds are kwargs the platform estimator overrides.
_OUT_OF_CORE_THRESHOLD_DEFAULT = OUT_OF_CORE_THRESHOLD_ROWS_DEFAULT
_FULL_FRAME_REJECT_DEFAULT = FULL_FRAME_REJECT_ROWS_DEFAULT


@entry_point
def run_pipeline(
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
    chunked_dispatcher_enabled: bool = True,
    multi_table_dispatch_enabled: bool = True,
    out_of_core_threshold_rows: int = _OUT_OF_CORE_THRESHOLD_DEFAULT,
    full_frame_reject_rows: int = _FULL_FRAME_REJECT_DEFAULT,
    out_of_core_budget_bytes: int | None = None,
    out_of_core_threads: int | None = None,
    use_byte_estimate_routing: bool = True,
    use_probe_routing: bool = True,
    key_provider: KeyProvider | None = None,
    out_of_core_reorder_threshold_rows: int | None = None,
    unified_slice_enabled: bool = True,
    progress: ProgressSink | None = None,
    quarantine_runtime: Any = None,
    _provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
    file_access: FileAccess | None = None,
    quarantine_path: str | None = None,
    base_dir: str | Path | None = None,
    subset_request: SubsetRequest | Literal["config", "skip"] = "config",
    resident_fallback: bool = False,
    stream_tables: frozenset[str] | None = None,
    tuning: RunTuning | None = None,
) -> ExecutionResult:
    """Execute a mixed mask + generate config end-to-end.

    `config` MUST be the validated dump from `PipelineConfig.model_validate`; no re-validation here.
    `sources` is the caller-loaded `Mapping[table_name -> pa.Table | LazySource]` for the mask-kind
    tables; pure-generate configs may pass `None` (or an empty dict). A `LazySource` entry is
    admitted to auto-chunk and the B7 split from its Parquet footer facts and
    streams when the output streams (a `TransactionalSink`, `_chunked_input`); otherwise it is
    resolved per-route -- see `_pipeline_sources`. `engine_version` flows into `compile_plan`'s
    audit-evidence stamping.

    Returns one `ExecutionResult` whose `outputs` covers every output table (generate + mask) and
    whose `table_kinds` field carries the per-table classification for the manifest stamping.

    BF1 (2026-06-26) distribution-fidelity surfacing. `fidelity_report` is the opt-in, default-OFF
    switch that attaches a per-mask-table `quality-report/v1` block under
    `ExecutionResult.quality_metrics` (key `fidelity_reports`). It is REPORT-ONLY: a low score never
    fails the job. Default-OFF leaves the hot path byte-for-byte unchanged, so golden /
    compat-corpus fixtures do not move. `now_iso` pins the report's `generated_at` for deterministic
    stamping (None -> wall clock). SECURITY: only the assembled, aggregate-only report is emitted;
    the intermediate snapshots (which carry category labels / raw values) are never attached. First
    slice is mask-kind tables, marginal-only (no joint_columns); generate-kind tables are skipped.

    A1 (2026-09-23) post-execution validation surfacing. `post_validation` is
    the opt-in, default-OFF switch that runs the post-execution scan suite
    (`validation.post.PostValidationRunner`) over the masked output and attaches
    a `quality_summary` manifest block under `ExecutionResult.quality_metrics`,
    mirroring `fidelity_report`'s default-OFF, report-shaped contract. Default-OFF
    leaves the hot path byte-for-byte unchanged (no `quality_summary`,
    `failed_checks`, or `post_validation_enforce` key), so golden / compat-corpus
    fixtures do not move; these are runtime kwargs, not `config` fields, so they
    never feed `pipeline_config_hash`. `post_validation_skip` names scans to skip;
    `post_validation_sample_size` caps the per-column `sampled_values` evidence
    (default 100). The suite needs the full frame resident, so an opted-in job is
    declined from the sequential / out-of-core routes (same as `fidelity_report`)
    and runs full-frame, or is fail-closed-rejected when too large -- it is never
    silently sent out-of-core where the checks cannot run. Job outcome is
    warn-only by default: a hard-failed scan is recorded in
    `quality_metrics["failed_checks"]` but the engine never fails the job.
    `post_validation_enforce` is emitted as
    `quality_metrics["post_validation_enforce"]` for the platform consumer to
    promote hard-fails to a job failure. SECURITY: only synthetic masked values
    reach the summary (R18); no source PII is emitted.

    `source_loader_schemas` is required with a `source_loader` and refused without one: it
    declares the Arrow schema of every table the loader serves, so the declaration check runs
    before the loader is called. A table the loader returns with other columns is refused.

    `subset_request`: `"config"` applies the config's `subset:` block, `"skip"` masks every row
    (a declared block stamps `{"applied": False}`), a `SubsetRequest` replaces it; else refused
    before any read. Applied, it stamps `quality_metrics["subset"]`; refused with a `source_loader`.

    Execution routing (`execution_mode`, `sink`, `source_loader`, `auto_chunk`,
    `chunk_size_rows`, `auto_chunk_threshold_rows`, `native_threads`,
    `chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`, `out_of_core_threshold_rows`,
    `full_frame_reject_rows`, `out_of_core_budget_bytes`, `explain_plan`) is
    documented in full on `_pipeline_routing` (the decisions, in a fixed order:
    relationship routing with SC2's fail-closed reject-before-read, then
    auto-chunk routing) and `_pipeline_auto_chunk` (the chunked lane: `native_threads`
    is its kernel thread budget, `chunked_dispatcher_enabled=False` its kill switch;
    `multi_table_dispatch_enabled=False` keeps multi-table jobs whole; with a `sink` the lane
    and a fully dispatched split stream into it, see `_chunked_output_sink`). They are runtime kwargs, never `config` fields: resource policies
    stay out of the profile-hashed, frozen-surface data contract. Masked values are route-neutral; on the
    auto-chunk route schema, types, nullability and metadata follow guarantee 3
    of docs/plans/2026-10-01-dispatcher-auto-chunk.md. The SC2 size thresholds
    default to 32 GB-box-calibrated constants (see `_planner`) and are kwargs the
    platform admission estimator can override; `execution_mode` gains
    `"out_of_core"` as an explicit fail-closed force and `"stream"` means "must stream"
    (`execution.pipeline._stream`).

    Sprint B2 (docs/plans/2026-07-10-oom-avoidance-routing-redesign.md §3.3/§11/§13):
    `use_probe_routing` (TB-5 default `True`; no effect without `use_byte_estimate_routing=True`,
    also default `True`; force either `False` to roll back) is the two-point micro-probe's fast-path
    RECOVERY for a job the static estimate over-downgrades. See `decide_execution_route` and
    `_pipeline_routing_signals.resolve_probe_recovery`.

    Execution-substrate knobs (mask-kind tables only; generate tables always run the synthesize
    path; the sequential route is pandas-only regardless of this knob -- see `_pipeline_routing`):

    - `fpe_chunk_count`: FPE per-value chunk parallelism on the pandas adapter.
    - `progress`: an optional `decoy_engine.progress.ProgressSink`
      that receives value-free run events (phases, route, per-table rate samples at most
      once per second, terminal). Observation only: output bytes never depend on it and
      a raising sink is counted, never propagated.
    - The keyed-mask secret is admitted before any source is read, through the process
      `secret_providers` registry with the cache disabled.

    It forwards to `select_execution_adapter`, which validates it up front: a non-positive-int count
    knob raises `ExecutionError` ``code='invalid_execution_knob'``, both BEFORE any profiling or
    plan compilation. When any knob is non-default the selected adapter identity and every knob
    value are stamped under ``quality_metrics["execution_adapter"]`` so a job's performance mode is
    reproducible from its manifest; the all-default path stamps nothing, keeping golden fixtures
    byte-identical.

    `quarantine_runtime` (F06): a `decoy_engine.declared_casting.ProtectedQuarantineRuntime`
    (sink + owner). Required, and checked before the source is read, by any column with
    `error_policy: quarantine`; the run returns its portable retrieval token on
    `ExecutionResult.quarantine_access`. A declared job runs on any route whose capabilities
    cover its contracts; an explicit `execution_mode` lacking one is refused before any read.
    `quarantine_path` replaces `quarantine.output_path` after the config hash; a blank or non-`str` is refused.

    `base_dir` is the pipeline YAML's folder: a relative `snapshot_file` and a relative
    `quarantine.output_path` resolve from it. `None` keeps the working-directory behavior. Through
    `run_pipeline_isolated` it must be an absolute `str` (the kwargs cross a JSON boundary).

    Under `auto`, a declared job that an admission layer kept off a route (mixed, chunked,
    unified slice, out-of-core, or the multi-table split) falls back to a capable route and says
    so: `quality_metrics["execution"]["declared_route_refusals"]` lists one value-free
    `{route, namespace, code, missing}` entry per route, taken from that route's own registered
    refusal. An undeclared job has no such key, and a forced `execution_mode` still refuses
    instead of falling back.

    `unified_slice_enabled` (default True since 2026-09-20; admission is the safety
    gate, pass False for legacy): see `_unified_slice.maybe_run_unified_slice`.

    `_provider_snapshot` (5a-faker) is a private, test/harness-only hook: an already-captured
    immutable custom-faker-provider view (`internal.faker_setup.snapshot_custom_faker_providers`)
    forwarded straight to the `generate_tables` call below, so the shadow-parity harness can pin
    this oracle call to the SAME registry snapshot as its own coordinator-side call. `None` (every
    real caller) resolves against the live registry.
    `resident_fallback`: a plain `auto` run reads whole each lazy source it cannot keep lazy.
    `tuning` (experimental): a `RunTuning` that holds the six rollout switches
    (`chunked_dispatcher_enabled`, `multi_table_dispatch_enabled`, `unified_slice_enabled`,
    `use_byte_estimate_routing`, `use_probe_routing`, `resident_fallback`) in one object. Passing
    it with any of those keywords set away from its default raises `TypeError`.
    `stream_tables` (only with `execution_mode="stream"`): a frozenset of mask table names. Admission
    still reads the whole config; only the named tables are read, masked and handed to the sink, and
    `sources` holds just those tables. The out-of-core route masks every table, so a narrowed run
    that needs it is refused. `stream_precheck(config)` is the config-only refusal of a declared
    casting job, called before any source is profiled.
    """
    tuning = resolve_run_tuning(
        tuning,
        chunked_dispatcher_enabled=chunked_dispatcher_enabled,
        multi_table_dispatch_enabled=multi_table_dispatch_enabled,
        unified_slice_enabled=unified_slice_enabled,
        use_byte_estimate_routing=use_byte_estimate_routing,
        use_probe_routing=use_probe_routing,
        resident_fallback=resident_fallback,
    )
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
        use_progress(progress) as _progress,
        _progress.run_scope(),
        stage,
    ):
        with _progress.phase("resolve"):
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
                chunked_dispatcher_enabled=tuning.chunked_dispatcher,
                multi_table_dispatch_enabled=tuning.multi_table_dispatch,
                out_of_core_threshold_rows=out_of_core_threshold_rows,
                full_frame_reject_rows=full_frame_reject_rows,
                out_of_core_budget_bytes=out_of_core_budget_bytes,
                out_of_core_threads=out_of_core_threads,
                use_byte_estimate_routing=tuning.byte_estimate_routing,
                use_probe_routing=tuning.probe_routing,
                key_provider=key_provider,
                out_of_core_reorder_threshold_rows=out_of_core_reorder_threshold_rows,
                unified_slice_enabled=tuning.unified_slice,
                provider_snapshot=_provider_snapshot,
                prepare_sources=prepare_transform_sources,
                quarantine_runtime=quarantine_runtime,
                secret_scope=secret_scope,
                base_dir=base_dir,
                subset_stage=stage,
                resident_fallback=tuning.resident_fallback,
                stream_tables=stream_tables,
            )
        ctx = with_stream_tables(
            _ctx.with_quarantine_path(ctx, quarantine_path, base_dir), stream_tables
        )
        ctx = _dispatch.with_post_scan_detectors(ctx, detectors)
        with collect_refusals() as refusals:
            decision = _ctx.decide_route(ctx)
            _dispatch.emit_route(_progress, decision)
            with run_native_threads(ctx.native_threads):
                result = _dispatch.execute_route(ctx, decision, refusals)
        return stage.stamp(with_native_notice(result, ctx.plan))
