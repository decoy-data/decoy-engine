"""The resident-fit decision for a job with no foreign keys: bytes a full-frame run holds.

`lower_bound_bytes` is the strict lower bound on those bytes; `resident_fit_verdict` turns facts
about one job into a `ResidentFit`; `store_resident_fit` is the single place that gathers the
facts, refuses, and stamps the verdict on the `RouteDecision`. Two earlier checks run before the
route exists, from the same verdict function: `check_pre_read` before a lazy source is read whole,
and `check_pre_transform` before a resident table is copied for its transforms.

`lower_bound_bytes` is pure: it reads the facts a caller supplies (an in-memory table, or a row
count and a schema from a Parquet footer) and nothing else. It opens no file, reads no lazy source,
detects no host memory and runs no probe. Every width below is a floor, so the sum is a bound the
real peak cannot undercut; a width that turned out too high would make the bound wrong, so the
S1 baseline measures peak against it on every workload.

Method follows the Arrow columnar layout (fixed-width values, 4 or 8 offset bytes per
variable-width row) and the pandas block layout (numpy width per cell, one object pointer per
string-like cell).
"""

from __future__ import annotations

import dataclasses
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine._capacity.codes import SEQUENTIAL_FIT_REFUSED, SEQUENTIAL_FIT_UNVERIFIED
from decoy_engine.execution.pipeline._resident_bytes import (
    TableBytesSpec,
    caller_table_spec,
    fit_bound_bytes,
    lazy_spec,
    lower_bound_bytes,
    resident_spec,
    serial_floor,
)
from decoy_engine.profile._readers import BOUNDED_FALLBACK_ROWS, LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._fk_keys import LosslessInts
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision

_logger = logging.getLogger(__name__)

# The kill ceiling `H` is the host or cgroup limit. `A = H * fraction` is the admission ceiling:
# it can prove a fit, never a refusal (a job between `A` and `H` runs today and still runs).
RESIDENT_ADMISSION_FRACTION: Final = 0.85

FIT: Final = "FIT"
INSUFFICIENT: Final = "INSUFFICIENT"
UNKNOWN: Final = "UNKNOWN"


@dataclass(frozen=True)
class ResidentFit:
    """The verdict on one job, stored on `RouteDecision.resident_fit`.

    `verdict` is `FIT`, `INSUFFICIENT` or `UNKNOWN` (the `CapacityVerdict` vocabulary, in capitals);
    `code` is the registered route or runtime code that says why. `estimated_bytes` is the figure
    the verdict rested on: the probe's measured peak, the static estimate, or the lower bound on a
    lower-bound refusal; 0 when nothing was priced. Numbers and tokens only, so it can go into
    `quality_metrics` and an error message as is.
    """

    verdict: str
    code: str
    table_count: int
    estimated_bytes: int
    lower_bound_bytes: int
    admission_ceiling_bytes: int
    kill_ceiling_bytes: int


@dataclass(frozen=True)
class FitCodes:
    """The two registered codes a lower-bound refusal and an unverified verdict carry."""

    refused: str
    unknown: str


NONFK_CODES: Final = FitCodes(
    reasons.runtime.NONFK_FULL_FRAME_CAPACITY_EXCEEDED, reasons.route.NONFK_FULL_FRAME_UNVERIFIED
)
SEQUENTIAL_CODES: Final = FitCodes(SEQUENTIAL_FIT_REFUSED, SEQUENTIAL_FIT_UNVERIFIED)


@dataclass(frozen=True)
class ProbeFacts:
    """What a two-point probe measured: `None` when it could not give a number."""

    estimated_bytes: int | None
    uniqueness_risk: bool = False


@dataclass(frozen=True)
class ResidentFitFacts:
    """Every number `resident_fit_verdict` reads. Gatherers build this; they never compare.

    `complete` is false when a table in the resident set could not be priced (a loader table has
    a schema and no row count), so `lower_bound_bytes` is a floor over the priced tables only:
    enough to refuse, never enough to prove a fit. `lower_bound_bytes` can only be too low and
    gates the refusal; `fit_bound_bytes` counts a caller table's buffers too, can only be too
    high, and gates both FIT branches. No gatherer may leave it out.
    """

    table_count: int
    lower_bound_bytes: int
    fit_bound_bytes: int
    static_estimate_bytes: int | None
    risk_columns: bool
    kill_ceiling_bytes: int
    complete: bool = True
    probe_applicable: bool = False
    probe: ProbeFacts | None = None
    codes: FitCodes = NONFK_CODES


def admission_ceiling_bytes(kill_ceiling_bytes: int) -> int:
    return int(kill_ceiling_bytes * RESIDENT_ADMISSION_FRACTION)


def resident_fit_verdict(facts: ResidentFitFacts) -> ResidentFit:
    """The one place the ceilings are compared. First match wins:

    1. `FB < A` (the fit bound), the static estimate with its calibration band under `A`, no risk column: fits.
    2. `LB > H`: refused; the input and one pandas copy alone cannot fit.
    3. A measured probe: fits when `FB < A` and its upper edge is under `A` with no risk column;
       refused when its estimate clears `H` by the whole calibration band.
    4. Anything else is unverified and runs as before.

    The static estimate alone never refuses (it over-prices pooled strings by up to 3x).
    """
    from decoy_engine.execution._mem_estimate import K_CALIBRATION_ERROR_BAND

    band = K_CALIBRATION_ERROR_BAND
    kill = facts.kill_ceiling_bytes
    admit = admission_ceiling_bytes(kill)
    lb = facts.lower_bound_bytes
    static = facts.static_estimate_bytes

    def verdict(kind: str, code: str, estimated: int) -> ResidentFit:
        return ResidentFit(kind, code, facts.table_count, estimated, lb, admit, kill)

    if (
        facts.complete
        and not facts.risk_columns
        and facts.fit_bound_bytes < admit
        and static is not None
        and static * (1 + band) < admit
    ):
        return verdict(FIT, reasons.route.NONFK_FULL_FRAME_FITS, static)
    if lb > kill:
        return verdict(INSUFFICIENT, facts.codes.refused, lb)
    measured = facts.probe.estimated_bytes if facts.probe is not None else None
    if facts.probe is not None and measured is not None:
        if measured > kill * (1 + band):
            return verdict(INSUFFICIENT, facts.codes.refused, measured)
        if (
            facts.complete
            and not facts.probe.uniqueness_risk
            and not facts.risk_columns
            and facts.fit_bound_bytes < admit
            and measured * (1 + band) < admit
        ):
            return verdict(FIT, reasons.route.NONFK_FULL_FRAME_PROBE_FITS, measured)
    return verdict(UNKNOWN, facts.codes.unknown, measured or static or 0)


def require_resident_fit(fit: ResidentFit) -> None:
    """Raise the shared capacity refusal when `fit` refuses; return otherwise."""
    if fit.verdict == INSUFFICIENT:
        from decoy_engine.execution._errors import nonfk_full_frame_capacity_error

        raise nonfk_full_frame_capacity_error(
            needed_bytes=fit.estimated_bytes, kill_ceiling_bytes=fit.kill_ceiling_bytes
        )


def resident_fit_metrics(fit: ResidentFit) -> dict[str, Any]:
    """The verdict as plain tokens, counts and bytes, the shape its `quality_metrics` block will take."""
    return dataclasses.asdict(fit)


def resident_names(ctx: PipelineRunContext, decision: RouteDecision) -> tuple[str, ...]:
    """The mask tables the full-frame executor will hold whole, in config order.

    A chunked route holds none; a multi-table split sends its dispatched tables to the lanes.
    """
    if decision.route_chunked:
        return ()
    dispatched = frozenset(decision.split.dispatched) if decision.split is not None else frozenset()
    return tuple(n for n, kind in ctx.table_kinds.items() if kind == "mask" and n not in dispatched)


def _in_scope(ctx: PipelineRunContext, decision: RouteDecision) -> bool:
    """Every condition for pricing a job lives here, so no caller copies one."""
    return (
        ctx.execution_mode == "auto"
        and ctx.has_mask_table
        and not ctx.graph.edges
        and decision.route == "full_frame"
        and bool(resident_names(ctx, decision))
    )


def store_resident_fit(
    ctx: PipelineRunContext,
    decision: RouteDecision,
    additional_resident: Iterable[pa.Table] = (),
) -> RouteDecision:
    """`decision` with its resident-fit verdict, or `decision` unchanged when out of scope.

    Raises the capacity refusal here, before the route opens an output, a cast run or a spool.
    The pre-transform verdict (a bound that fell in `[A, H]`) caps a fit at `UNKNOWN`; on a route
    this check does not price, it is carried on its own.
    """
    from decoy_engine.execution.pipeline import _sequential_fit as sequential_fit

    pre_transform = ctx.prepared.pre_transform_fit
    if sequential_fit.in_scope(ctx, decision):
        sequential_fit.price(ctx, decision)
        return decision
    if not _in_scope(ctx, decision):
        return (
            decision
            if pre_transform is None
            else dataclasses.replace(decision, resident_fit=pre_transform)
        )
    fit = gather_resident_fit(ctx, decision, additional_resident)
    require_resident_fit(fit)
    if pre_transform is not None and fit.verdict == FIT:
        fit = dataclasses.replace(
            fit, verdict=UNKNOWN, code=reasons.route.NONFK_FULL_FRAME_UNVERIFIED
        )
    if fit.verdict == UNKNOWN:
        _logger.info("resident fit unverified: %s", fit.code)
    return dataclasses.replace(decision, resident_fit=fit)


def kill_ceiling() -> int | None:
    """The host or cgroup kill ceiling `H`, or `None` when it cannot be detected.

    The one detector for every resident-fit caller, the isolated readback included."""
    from decoy_engine.execution import out_of_core
    from decoy_engine.execution._errors import ExecutionError

    try:
        return out_of_core.detect_effective_memory_bytes()
    except ExecutionError as exc:
        if exc.code != reasons.runtime.OUT_OF_CORE_MEMORY_DETECTION_FAILED:
            raise
        return None


def check_pre_read(
    config: dict[str, Any],
    sources: Mapping[str, pa.Table | LazySource],
    tables: Iterable[str],
    *,
    graph: Any,
    kill_ceiling_bytes: int | None = None,
) -> None:
    """Refuse before `tables`, lazy Parquet sources about to be read whole, are read.

    Only a strict lower bound from each footer can refuse (rows and schema, no read). The route
    is not decided yet, so a table is priced at its input bytes only, even for a vault run (the
    chunked lane still bounds a vault job). A job that ends on full-frame is priced at the full
    bound in `decide_route`. A CSV or fixed-width source has no footer, is not priced, and is read
    as before. A job with a foreign key is out of scope.
    """
    from decoy_engine.config import classify_table_kinds

    kinds = classify_table_kinds(config)
    if graph.edges or "mask" not in kinds.values():
        return
    kill = kill_ceiling_bytes if kill_ceiling_bytes is not None else kill_ceiling()
    if kill is None:
        return
    specs: list[TableBytesSpec] = []
    for name in sorted(tables):
        source = sources.get(name)
        footer = footer_or_none(source) if isinstance(source, LazySource) else None
        if footer is not None:
            specs.append(lazy_spec(*footer, charge_pandas=False))
    if specs:
        require_resident_fit(_lower_bound_verdict(lower_bound_bytes(specs), kill, len(specs)))


def check_pre_transform(
    config: Mapping[str, Any],
    sources: Mapping[str, pa.Table | LazySource],
    graph: Any,
    execution_mode: str,
    kill_ceiling_bytes: int | None = None,
) -> ResidentFit | None:
    """Refuse before a resident table is copied to pandas for its transforms.

    For each transform-bearing resident table the strict bound is every resident input byte plus
    that table's own pandas copy; the largest across the serial loop is judged. `None` when the
    bound constrains nothing (it is under the admission ceiling) or the job is out of scope
    (not `auto`, no mask table, or a foreign key). Otherwise the `UNKNOWN` verdict, which
    `store_resident_fit` folds into the run's final verdict.
    """
    from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
    from decoy_engine.execution._transforms_table import null_bearing_int_columns

    if execution_mode != "auto" or graph.edges:
        return None
    targets = sorted(
        transform_bearing_mask_tables(config)
        & {n for n, t in sources.items() if isinstance(t, pa.Table)}
    )
    if not targets:
        return None
    kill = kill_ceiling_bytes if kill_ceiling_bytes is not None else kill_ceiling()
    if kill is None:
        return None
    resident = {
        n: caller_table_spec(t, charge_pandas=False, exact_ints=null_bearing_int_columns(t))
        for n, t in sources.items()
        if isinstance(t, pa.Table)
    }
    pending = dict.fromkeys(targets)
    bound = serial_floor(resident, pending)
    fit_bound = serial_floor(resident, pending, bound=fit_bound_bytes)
    # No static estimate exists yet. Zero lets the ladder answer `FIT` for a bound under `A`,
    # which here only means "this check constrains nothing".
    fit = _lower_bound_verdict(
        bound, kill, len(targets), static_estimate_bytes=0, fit_bound=fit_bound
    )
    require_resident_fit(fit)
    return None if fit.verdict == FIT else fit


def check_readback(
    held: Iterable[TableBytesSpec],
    pending: Iterable[TableBytesSpec],
    *,
    kill_ceiling_bytes: int | None,
) -> ResidentFit | None:
    """The verdict for a driver that holds `held` and is about to decode `pending`.

    The strict lower bound over both, `charge_pandas=False` throughout: the driver keeps Arrow
    tables and never converts them. Only a bound above `H` is `INSUFFICIENT`; every other bound
    is `UNKNOWN`, so a caller decodes on it. `None` when `kill_ceiling_bytes` is `None` (no
    ceiling detected, so nothing to compare with). The caller detects the ceiling once.
    """
    if kill_ceiling_bytes is None:
        return None
    held, pending = tuple(held), tuple(pending)
    bound = lower_bound_bytes([*held, *pending])
    return _lower_bound_verdict(bound, kill_ceiling_bytes, len(held) + len(pending))


def _lower_bound_verdict(
    bound: int,
    kill: int,
    table_count: int,
    *,
    static_estimate_bytes: int | None = None,
    fit_bound: int | None = None,
) -> ResidentFit:
    """The verdict a lower bound alone can give: refused beyond `H`, else unverified.

    Without a static estimate the ladder cannot answer `FIT`, so a bound alone never proves a fit.
    `fit_bound` is the figure the FIT branches test; it defaults to `bound`.
    """
    return resident_fit_verdict(
        ResidentFitFacts(
            table_count=table_count,
            lower_bound_bytes=bound,
            fit_bound_bytes=bound if fit_bound is None else fit_bound,
            static_estimate_bytes=static_estimate_bytes,
            risk_columns=False,
            kill_ceiling_bytes=kill,
            complete=static_estimate_bytes is not None,
        )
    )


def gather_resident_fit(
    ctx: PipelineRunContext,
    decision: RouteDecision,
    additional_resident: Iterable[pa.Table] = (),
) -> ResidentFit:
    """Read the job's sizes and the host ceiling; run a probe only when the ladder needs one.

    Gathers numbers and calls `resident_fit_verdict`; it compares nothing itself.
    """
    names = resident_names(ctx, decision)
    kill = kill_ceiling()
    if kill is None:
        # No ceiling to compare with: the job runs as it did before this check existed.
        return ResidentFit(
            UNKNOWN, reasons.route.NONFK_FULL_FRAME_UNVERIFIED, len(names), 0, 0, 0, 0
        )
    tables = _priced_tables(ctx, names)
    specs = [*tables.specs, *(resident_spec(t, charge_pandas=False) for t in additional_resident)]
    facts = ResidentFitFacts(
        table_count=len(names),
        lower_bound_bytes=lower_bound_bytes(specs),
        fit_bound_bytes=fit_bound_bytes(specs),
        static_estimate_bytes=_static_estimate(ctx, names),
        risk_columns=bool(_risk_columns(ctx, names)),
        kill_ceiling_bytes=kill,
        complete=tables.complete,
        probe_applicable=_probe_applicable(ctx, names),
    )
    verdict = resident_fit_verdict(facts)
    if verdict.verdict == UNKNOWN and facts.probe_applicable:
        facts = dataclasses.replace(facts, probe=_run_probe(ctx, names, kill))
        verdict = resident_fit_verdict(facts)
    return verdict


@dataclass(frozen=True)
class _PricedTables:
    specs: tuple[TableBytesSpec, ...]
    complete: bool


def _priced_tables(ctx: PipelineRunContext, names: tuple[str, ...]) -> _PricedTables:
    """A size spec per table the run holds; a table with no readable size marks the set incomplete.

    The fit bound is main's bound, so it sees every table main priced. The refusal floor sees less:
    a caller table adds no input bytes to it (its buffers may be mapped or shared, so their size
    proves no residency), and neither does a lazy table that is reshaped in turn. Both carry
    `input_proven=False`. A caller table's reread is charged where the conversion shape is proven.
    Its static estimate comes from the profile and stays exact, so it is still a complete table. A
    lazy table is priced from its footer with no reread term: nothing is read."""
    # The full-frame adapter rereads `lossless.for_table` plus every null-bearing integer.
    from decoy_engine.execution._fk_keys import exact_read_columns

    lossless = ctx_lossless(ctx)
    specs: list[TableBytesSpec] = []
    complete = True
    for name in names:
        source = ctx.caller_sources.get(name)
        proven = conversion_shape_proven(ctx, name)
        if isinstance(source, pa.Table):
            selected = (
                exact_read_columns(source, lossless.for_table(name, source)) if proven else ()
            )
            specs.append(caller_table_spec(source, exact_ints=selected))
        elif isinstance(source, LazySource):
            footer = footer_or_none(source)
            held = input_held_whole(ctx, name, source)
            if footer is None:
                complete = False
            else:
                # A table reshaped in turn is not proven held with the others, so the refusal
                # floor skips its input; the fit bound counts it, as main did.
                spec = lazy_spec(*footer)
                specs.append(spec if held else dataclasses.replace(spec, input_proven=False))
            complete = complete and held
        else:
            complete = False
    return _PricedTables(tuple(specs), complete)


def input_held_whole(ctx: PipelineRunContext, name: str, source: object) -> bool:
    """True only when `name`'s input bytes are resident at the same moment as the other tables'.

    Adding a table's input bytes to the simultaneous sum is a floor only if the engine itself
    holds those bytes for the whole run. A `LazySource` is read into the engine's pool and held
    together with the rest only when nothing reshapes it table by table (`_reshaped_in_turn`).
    A caller `pa.Table` is never charged: its buffers can be memory-mapped or shared slices, so
    their size is not a proven floor. Anything else is charged 0, which keeps the floor one-way.
    """
    return isinstance(source, LazySource) and not _reshaped_in_turn(ctx, name)


def _declared_cast_tables(ctx: PipelineRunContext) -> set[str]:
    declared = getattr(ctx.plan, "declared_casting", None)
    return {c.table for c in declared.columns} if declared is not None else set()


def _reshaped_in_turn(ctx: PipelineRunContext, name: str) -> bool:
    """True when `name` is changed table by table before the mask: a pending lazy transform
    (`resolve_resident_sources` loads, transforms and shrinks each in turn), a declared cast (the
    cast loop keeps each typed result and releases its raw input), or a subset (it drops rows).
    The one list of those cases; both the input and the conversion predicate ask it."""
    return (
        name in ctx.prepared.lazy
        or name in _declared_cast_tables(ctx)
        or ctx.config.get("subset") is not None
    )


def conversion_shape_proven(ctx: PipelineRunContext, table: str) -> bool:
    """True only when `table` reaches the pandas adapter with exactly the rows and columns priced.

    The pandas reread term is a floor only if the converted table is the priced one. An allowlist:
    a mask table that nothing reshapes in turn (`_reshaped_in_turn`) and, for a loader job, one
    the loader already prepared. Anything else is unproven and is charged no reread, which keeps
    the floor one-way. Every pricing path asks this one question.
    """
    return (
        ctx.table_kinds.get(table) == "mask"
        and not _reshaped_in_turn(ctx, table)
        and (ctx.source_loader is None or table in ctx.prepared.prepared)
    )


def ctx_lossless(ctx: PipelineRunContext) -> LosslessInts:
    """The integer columns the run's pandas conversion rereads as exact integers: the one set
    both the full-frame and the sequential pricing take, built from the run's plan."""
    from decoy_engine.execution._fk_keys import lossless_int_columns

    return lossless_int_columns(ctx.plan, ctx.registry, ctx.graph)


def footer_or_none(source: LazySource) -> tuple[int, pa.Schema] | None:
    # A footer that cannot be read leaves the table unpriced; the whole read later raises its
    # own coded error, so nothing is hidden by declining to price it here.
    try:
        facts = source.footer_facts()
    except Exception:
        return None
    return facts.num_rows, facts.schema


def _profile_tables(ctx: PipelineRunContext, names: tuple[str, ...]) -> list[Any]:
    from decoy_engine.execution._transforms_admission import routing_profile

    profile = routing_profile(ctx.profile, ctx.caller_sources, ctx.prepared.prepared)
    return [t for t in profile.tables if t.name in names]


def _static_estimate(ctx: PipelineRunContext, names: tuple[str, ...]) -> int | None:
    from decoy_engine.execution._mem_estimate import estimate_peak_bytes
    from decoy_engine.execution._pipeline_routing_samples import _mask_specs

    specs = _mask_specs(_profile_tables(ctx, names), ctx.caller_sources)
    return estimate_peak_bytes(specs, "full_frame").estimated_bytes


def _risk_columns(ctx: PipelineRunContext, names: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Columns near their cardinality ceiling, judged on the sample the profile read."""
    from decoy_engine.execution._probe import sampled_uniqueness_risk

    tables = _profile_tables(ctx, names)
    rows = {t.name: t.row_count for t in tables}
    distinct: dict[tuple[str, str], int] = {}
    non_null: dict[tuple[str, str], int] = {}
    for t in tables:
        sample = min(t.row_count, BOUNDED_FALLBACK_ROWS)
        for c in t.columns:
            if c.distinct_count is not None:
                distinct[(t.name, c.name)] = c.distinct_count
                non_null[(t.name, c.name)] = max(sample - c.null_count, 0)
    return sampled_uniqueness_risk(rows, distinct, non_null)


def _probe_applicable(ctx: PipelineRunContext, names: tuple[str, ...]) -> bool:
    """A probe measures the whole forced full-frame job in a child process, so it needs resident
    tables, ambient file access and a resident set that is every mask table."""
    mask_tables = [n for n, kind in ctx.table_kinds.items() if kind == "mask"]
    return (
        len(_profile_tables(ctx, names)) == len(names)
        and fileaccess.is_ambient()
        and ctx.config.get("subset") is None
        and set(names) == set(mask_tables)
        and all(isinstance(ctx.caller_sources.get(n), pa.Table) for n in names)
    )


def _run_probe(ctx: PipelineRunContext, names: tuple[str, ...], kill: int) -> ProbeFacts:
    from decoy_engine.execution import _probe
    from decoy_engine.execution._mem_estimate import raw_data_bytes
    from decoy_engine.execution._pipeline_routing_samples import _mask_specs

    tables = _profile_tables(ctx, names)
    raw = raw_data_bytes(_mask_specs(tables, ctx.caller_sources))
    largest = max(tables, key=lambda t: t.row_count)
    try:
        result = _probe.probe_peak_bytes(
            ctx.config,
            dict(ctx.caller_sources),
            reference_table=largest.name,
            target_rows=largest.row_count,
            uniqueness_risk_columns=_risk_columns(ctx, names),
            raw_floor_bytes=raw.priceable_bytes if raw.is_priceable else None,
            mem_cap_bytes=kill,
            timeout_s=_probe.DEFAULT_PROBE_TIMEOUT_S,
            engine_version=ctx.engine_version,
            risk_policy="measure",
            deferred=ctx.deferred_probes,
        )
    except Exception as exc:
        # The probe only adds evidence. A job it cannot run (a prepared transform changed the
        # schema, a child failed to start) stays unverified and runs as it did before.
        _logger.info("resident fit probe unavailable: %s", type(exc).__name__)
        return ProbeFacts(None)
    return ProbeFacts(result.estimated_peak_bytes, result.uniqueness_risk)
