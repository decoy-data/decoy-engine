"""Advisory job estimate: route + peak memory + runtime band (job-time-estimator Slice 2).

`estimate_job` is the shared, PUBLIC primitive the CLI (`decoy validate preflight`) and the
platform (preview / job create) call to show "this will take ~X and need ~Y RAM"
BEFORE running. Advisory per the §CAP lock: it never gates, never raises (an
unpriceable or error case returns a flagged result, not an exception), and never
changes routing.

It composes three existing pieces plus the new runtime band:
  route   -- `decide_execution_route` (the same row-count decision the real run
             makes; the byte-estimate refinement is a run-time concern we skip here)
  peak    -- `estimate_peak_bytes` over the job's size specs
  runtime -- `_throughput_calibration` (coarse, host-caveated, confidence-banded)

Input is a BOUNDED SAMPLE, not metadata-only and not a full read: `profile_source`
reads up to ~10k rows per source. The reported route is a coarse layer-1 prediction
(it omits later chunk/native dispatch and mixed admission).

String pricing: a variable-width column is priced from a bounded sample (at most 10,000 rows)
of its source file, read the way the CLI reads it. A column that cannot be priced (no sample, an
all-null sample, a type with no size model) leaves the job `priceable=False` with the route
still reported, rather than a guessed number.

Lifecycle (F24): next to the execute-phase `peak_bytes`, `lifecycle_peak_bytes` is the largest
of the ingest, execute and write phase peaks for a caller that reads every file source whole,
holds inputs and outputs, and writes the last target. `limiting_phase` names it. Advisory like
the rest: the `--chunked` CLI path and lazy handoff are over-predicted, subset jobs are not
priced, and vault maps, post-scan baselines and quarantine frames are not priced. A generate-only
or mixed job gets the lifecycle fields too (generated tables: no ingest, the resident generated
bytes and the largest unique working set in execute, the Arrow outputs in write), while its
`peak_bytes` keeps its value: None for generate-only, and a mixed job stays `priceable=False`.
A file that changes between the estimate and the run only
makes the estimate stale. A sample taken from the head of a file under-prices a file whose later
rows are wider.

Route decision is MIRRORED from `capacity.py`'s prelude rather than shared: that
module early-returns for a non-relational job BEFORE compiling, so a shared helper
would change its tested behavior. The route itself comes from `decide_execution_route`
(the engine's own tested function, the same call `run_pipeline` makes), so its
correctness is inherited; we deliberately take the row-count route and skip
`capacity.py`'s out-of-core byte-estimate PROMOTION (a run-time refinement), so the
two functions' returned routes can differ for an OOC-eligible FK job -- by design.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from decoy_engine import fileaccess
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._throughput_calibration import (
    RuntimeBand,
    estimate_generation_runtime_band,
    estimate_mask_runtime_band,
)
from decoy_engine.execution._transforms_gate import post_scan_resident_for
from decoy_engine.fileaccess import FileAccess

if TYPE_CHECKING:
    from decoy_engine.execution.pipeline._lifecycle import Phase

_PEAK_PATHS = frozenset({"full_frame", "out_of_core", "sequential"})


@dataclass(frozen=True)
class JobEstimate:
    """Advisory estimate for a job. `route` is always reported; `peak_bytes` and
    `runtime` are None when the job is unpriceable (a variable-width column with
    no sample, or an error deriving the estimate), with `notes` explaining why."""

    route: str
    priceable: bool
    peak_bytes: int | None = None
    runtime: RuntimeBand | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)
    lifecycle_peak_bytes: int | None = None
    limiting_phase: Literal["ingest", "execute", "write"] | None = None
    phase_bytes: tuple[tuple[str, int], ...] = ()


def _generation_rows(config: dict[str, Any]) -> tuple[int, bool]:
    """Total declared generate-table row count, and whether any count was declared.

    An explicit row_count of 0 is declared zero-work, distinct from an undeclared
    count: the caller prices the former and flags the latter unpriceable."""
    total = 0
    declared = False
    for table in config.get("tables", []) or []:
        rows = table.get("row_count")
        if rows is None:
            rows = table.get("rows")
        if isinstance(rows, int) and not isinstance(rows, bool) and rows >= 0:
            total += rows
            declared = True
    return total, declared


@fileaccess.entry_point
def estimate_job(
    config_dump: dict[str, Any], base_dir: Path | str, *, file_access: FileAccess | None = None
) -> JobEstimate:
    """Estimate `config_dump`'s route, peak memory, and runtime band without
    running it. Advisory: returns a flagged `JobEstimate`, never raises.

    `config_dump` is `PipelineConfig.model_validate(raw).model_dump()`; `base_dir`
    is the directory relative `sources[*].path` resolve against (as `decoy run`)."""
    try:
        return _estimate(config_dump, base_dir)
    except Exception as exc:
        # Name only the exception TYPE: formatting `exc` itself can raise (a broken
        # __str__), which would escape the advisory contract's never-raises guarantee.
        return JobEstimate(
            route="unknown",
            priceable=False,
            notes=(f"estimate unavailable ({type(exc).__name__})",),
        )


def _estimate(config_dump: dict[str, Any], base_dir: Path | str) -> JobEstimate:
    if config_dump.get("subset") is not None:
        return JobEstimate(route="subset", priceable=False, notes=("not applicable: subset",))
    from decoy_engine.execution._guards import prepare_declared_execution_sources
    from decoy_engine.execution._mem_estimate import estimate_peak_bytes, raw_data_bytes
    from decoy_engine.execution._pipeline_context import classify_table_kinds
    from decoy_engine.execution._pipeline_routing import decide_execution_route
    from decoy_engine.execution._pipeline_routing_signals import (
        largest_mask_table_rows_from_profile,
        out_of_core_admission,
    )
    from decoy_engine.execution.capacity import _resolved_config_copy
    from decoy_engine.plan import compile_plan
    from decoy_engine.plan._seed import _normalize_job_seed_int
    from decoy_engine.plan.checks._containers import check_config_containers
    from decoy_engine.profile import DeclarationRequest, profile_source
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.relationships import (
        build_namespace_registry,
        build_relationship_graph,
        check_orphan_fk_policy_completeness,
    )
    from decoy_engine.release import __version__ as engine_version

    config = _resolved_config_copy(config_dump, Path(base_dir))
    check_config_containers(config)
    table_kinds = classify_table_kinds(config)
    has_mask = any(k == "mask" for k in table_kinds.values())
    has_generate = any(k == "generate" for k in table_kinds.values())

    prepared = prepare_declared_execution_sources(DeclarationRequest.for_descriptors(config))
    profile = profile_source(config, seed=_normalize_job_seed_int(config), declared=prepared)
    registry = get_default_registry()
    plan = compile_plan(
        config,
        profile,
        decoy_engine_version=engine_version,
        base_dir=Path(base_dir),
        sources=NO_SOURCES,
    )
    ns_registry = build_namespace_registry(config, profile)
    orphan_lookup = check_orphan_fk_policy_completeness(config, profile.relationships)
    graph = build_relationship_graph(
        profile.relationships, namespace_registry=ns_registry, orphan_policy_lookup=orphan_lookup
    )
    compatible, reject_code = out_of_core_admission(plan, registry=registry, graph=graph)
    size_signal = largest_mask_table_rows_from_profile(profile, table_kinds=table_kinds)
    largest_rows, largest_rows_exact = size_signal if size_signal is not None else (None, True)

    route, _reason = decide_execution_route(
        profile,
        has_generate_table=has_generate,
        has_mask_table=has_mask,
        fidelity_report=False,
        vault_writer=None,
        execution_mode="auto",
        graph=graph,
        resolved_substrate="pandas",
        out_of_core_compatible=compatible,
        out_of_core_reject_code=reject_code,
        largest_table_rows=largest_rows,
        largest_table_rows_exact=largest_rows_exact,
        # Row-count route (no resident read); the byte-estimate refinement is a
        # run-time concern. Advisory estimate, so this is the honest coarse route.
        use_byte_estimate_routing=False,
        use_probe_routing=False,
        # Post-scan integrity needs the resident output, so it disqualifies sequential/out-of-core.
        post_scan_resident=post_scan_resident_for(config),
    )

    path = route if route in _PEAK_PATHS else "full_frame"

    # Generate-only: runtime is row/provider-bound. The execute-phase `peak_bytes` is not priced
    # (v1 scopes it to mask tables), so priceable=True with peak_bytes=None is intentional; the
    # lifecycle fields are filled.
    if has_generate and not has_mask:
        rows, declared = _generation_rows(config)
        if not declared:
            return JobEstimate(route, priceable=False, notes=("generate row count undeclared",))
        life = _lifecycle_stage(None, config, path, plan, generated=True)
        return JobEstimate(
            route,
            priceable=True,
            runtime=estimate_generation_runtime_band(rows),
            notes=life.notes,
            lifecycle_peak_bytes=life.peak_bytes,
            limiting_phase=life.limiting_phase,
            phase_bytes=life.phase_bytes,
        )

    mask_tables = [t for t in profile.tables if table_kinds.get(t.name) == "mask"]
    # Widths come from a bounded sample of each source. A failed sample falls back to the
    # profile-only specs, where a variable-width column is unpriceable (the honest limit the
    # engine's own byte-estimate router has).
    sampled, specs = _sample_stage(config, mask_tables)
    # A mixed job's `peak_bytes` and runtime are not priced (refuse rather than under-price); its
    # lifecycle holds the mask route's terms plus the generated tables.
    if has_generate:
        life = _lifecycle_stage(sampled, config, path, plan, generated=True)
        return JobEstimate(
            route,
            priceable=False,
            notes=("mixed mask+generate job: generated volume is not priced", *life.notes),
            lifecycle_peak_bytes=life.peak_bytes,
            limiting_phase=life.limiting_phase,
            phase_bytes=life.phase_bytes,
        )
    raw = raw_data_bytes(specs)
    if not raw.is_priceable:
        cols = ", ".join(f"{table}.{column}" for table, column in raw.unpriceable_columns[:3])
        return JobEstimate(
            route,
            priceable=False,
            notes=(
                f"unpriceable variable-width column(s) without a sample: {cols}",
                *sampled.notes,
            ),
        )

    peak = estimate_peak_bytes(specs, path)  # type: ignore[arg-type]
    runtime = estimate_mask_runtime_band(raw.priceable_bytes, route)
    notes: tuple[str, ...] = ()
    if route not in _PEAK_PATHS:
        notes = (f"route {route!r} priced as full_frame (no dedicated model)",)
    life = _lifecycle_stage(sampled, config, path, plan)
    return JobEstimate(
        route,
        priceable=peak.estimated_bytes is not None,
        peak_bytes=peak.estimated_bytes,
        runtime=runtime,
        notes=(*notes, *life.notes),
        lifecycle_peak_bytes=life.peak_bytes,
        limiting_phase=life.limiting_phase,
        phase_bytes=life.phase_bytes,
    )


def _sample_stage(config: dict[str, Any], mask_tables: list[Any]) -> tuple[Any, tuple[Any, ...]]:
    """The sampled per-table inputs and the size specs priced from them. Any failure becomes a
    note and the profile-only specs, never an exception."""
    from decoy_engine.execution._pipeline_routing_signals import _mask_specs
    from decoy_engine.execution.pipeline import _lifecycle, _lifecycle_inputs

    try:
        sampled = _lifecycle_inputs.read_samples(config, mask_tables)
        if sampled.tables is not None:
            return sampled, _lifecycle_inputs.table_specs(sampled.tables)
    except Exception as exc:
        note = _lifecycle.NOTE_FAILED.format(error=type(exc).__name__)
        sampled = _lifecycle_inputs.Outcome(None, (note,))
    return sampled, _mask_specs(mask_tables, {})


@dataclass(frozen=True)
class _LifecycleFields:
    peak_bytes: int | None = None
    limiting_phase: Phase | None = None
    phase_bytes: tuple[tuple[Phase, int], ...] = ()
    notes: tuple[str, ...] = ()


def _lifecycle_stage(
    sampled: Any, config: dict[str, Any], path: str, plan: Any, *, generated: bool = False
) -> _LifecycleFields:
    """The lifecycle fields, or defaults plus a note. Never raises. `sampled` is None for a
    generate-only job; `generated` adds the generate tables of a generate or mixed job."""
    from decoy_engine.execution.pipeline import _lifecycle, _lifecycle_generate, _lifecycle_inputs

    if sampled is not None and sampled.tables is None:
        return _LifecycleFields(notes=sampled.notes)
    try:
        mask: tuple[Any, ...] = ()
        estimated = False
        if sampled is not None:
            attached = _lifecycle_inputs.attach_targets(sampled.tables, config)
            if attached.tables is None:
                return _LifecycleFields(notes=attached.notes)
            outputs = _lifecycle_inputs.attach_outputs(attached.tables, plan)
            if outputs.tables is None:
                return _LifecycleFields(notes=outputs.notes)
            mask = outputs.tables
            estimated = any(not t.rows_exact for t in attached.tables)
        extra = None
        if generated:
            made = _lifecycle_generate.generated_inputs(config)
            if made.inputs is None:
                return _LifecycleFields(notes=made.notes)
            extra = made.inputs
        result = _lifecycle.lifecycle_peak(
            _lifecycle.PhaseInputs(path=path, tables=mask, generated=extra)  # type: ignore[arg-type]
        )
    except Exception as exc:
        return _LifecycleFields(notes=(_lifecycle.NOTE_FAILED.format(error=type(exc).__name__),))
    return _LifecycleFields(
        peak_bytes=result.peak_bytes,
        limiting_phase=result.limiting_phase,
        phase_bytes=result.phase_bytes,
        notes=(_lifecycle.NOTE_ROWS_ESTIMATED,) if estimated else (),
    )


__all__ = ["JobEstimate", "estimate_job"]
