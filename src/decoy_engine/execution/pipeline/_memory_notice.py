"""One memory assessment per run, and the one notice it may send.

A job that holds a table or its output is priced from the run's own profile (row counts and the
sampled average lengths the profiler already measured, no second read) with the size model of
`_mem_estimate`. The notice goes out when that price, scaled by `NOTICE_FACTOR`, exceeds the
memory limit; an admission that used to be a refusal sends it whatever the price says. It never
stops a job.

Source pattern: the estimate-and-warn step of a query planner (PostgreSQL's `work_mem` costing,
Spark's broadcast size hint), where a size estimate informs and only a proven bound refuses.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import wraps
from typing import TYPE_CHECKING, Any, Final, TypeVar

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.progress import get_active_channel
from decoy_engine.reasons import Phase, ReasonContext, ReasonRecord

if TYPE_CHECKING:
    from decoy_engine.execution._mem_estimate import FullFrameFit, TableSizeSpec
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution._pipeline_routing import BoundedAdmission
    from decoy_engine.profile import Profile

T = TypeVar("T")

# Peak to price at 4M rows was 0.70 for a 4-column table and 0.36 for a 30-column one, so no one
# factor fits both: 0.85 is a compromise, the notice at about 82% and 42% of the limit in real use.
NOTICE_FACTOR: Final = 0.85

# The width of a column nothing measures (no value in it, or no facts yet): unknown is not silent.
UNKNOWN_WIDTH_BYTES: Final = 64.0


@dataclass(frozen=True)
class MemoryAssessment:
    """What a holding job may need and the limit it is compared with, in bytes."""

    need_bytes: int
    limit_bytes: int
    limit_is_container: bool

    def counts(self) -> dict[str, int]:
        return {
            "need_bytes": self.need_bytes,
            "limit_bytes": self.limit_bytes,
            "limit_is_container": int(self.limit_is_container),
        }


@dataclass
class _Run:
    assessment: MemoryAssessment | None = None
    sent: bool = False
    # The refusal reason and budget of a job routing used to refuse, once it is admitted.
    relaxed: tuple[str, int | None] | None = None
    alone: bool = False  # admitted unconfirmed: only one table over the limit by itself refuses
    routed_bytes: int | None = None  # the price routing judged an admitted job by
    sink_open: bool = False  # no sink given, and with one this route might hold nothing
    early: bool = False  # sent on a price taken before the route was known


_run: ContextVar[_Run | None] = ContextVar("decoy_memory_notice", default=None)
# Apart from the run record: a physical plan is captured outside any run and measures too.
_measured: ContextVar[list[int] | None] = ContextVar("decoy_probe_peak", default=None)


@contextmanager
def notice_scope() -> Iterator[None]:
    """One record for one run or plan: preparation, routing and result share it."""
    token = _run.set(_Run())
    try:
        yield
    finally:
        _run.reset(token)


def assessment() -> MemoryAssessment | None:
    """The assessment of the current run, when a holding phase could be priced."""
    held = _run.get()
    return None if held is None else held.assessment


def sent_assessment() -> MemoryAssessment | None:
    """The assessment the notice carried, or `None` when no notice went out."""
    held = _run.get()
    return None if held is None or not held.sent else held.assessment


@contextmanager
def measured_peak() -> Iterator[list[int]]:
    """Collects what the routing probe measures inside the block."""
    box: list[int] = []
    token = _measured.set(box)
    try:
        yield box
    finally:
        _measured.reset(token)


def note_probe(estimated_bytes: int | None) -> None:
    """Keep the routing probe's measured peak: only that figure may refuse against the limit."""
    box = _measured.get()
    if box is not None and estimated_bytes is not None:
        box.append(estimated_bytes)


def with_peak(fit: FullFrameFit | None, box: list[int]) -> FullFrameFit | None:
    """`fit`, carrying the measured peak so every comparison of it sees the same figure."""
    return fit if fit is None or not box else replace(fit, probe_peak_bytes=box[-1])


# The linked jobs no bounded route can run: a key cycle, and a job whose output is checked as a whole.
_HELD_WHOLE: Final = (
    reasons.route.CROSS_TABLE_CYCLE,
    reasons.route.FIDELITY_REPORT_REQUESTED,
    reasons.route.POST_VALIDATION_REQUESTED,
)


def held_reason(admission: BoundedAdmission | None) -> str | None:
    """The router's reason to hold this job, when it is one that can refuse before the read."""
    reason = None if admission is None else admission.held_reason
    return reason if reason in _HELD_WHOLE else None


def admits_with_notice(
    fits: bool | None, fit: FullFrameFit | None, reason: str, *, vault_writer: object
) -> bool:
    """True when the routing may hold a job it cannot show to fit, and owes the notice for it.

    Only an automatic, priced, pure-mask linked job that has to hold its tables. A vault keeps
    its own refusal, and so does a job with no price or no known host limit. A probe whose
    measured peak is over the limit by its whole error band still refuses. The limit is the one
    the fit was judged against, so a physical plan reads no host state.
    """
    from decoy_engine.execution._mem_estimate import K_CALIBRATION_ERROR_BAND

    if fits is None or vault_writer is not None or reason not in _HELD_WHOLE:
        return False
    if fit is None or fit.host_limit_bytes is None:
        return False
    ceiling = fit.host_limit_bytes * (1 + K_CALIBRATION_ERROR_BAND)
    if fit.probe_peak_bytes is not None and fit.probe_peak_bytes > ceiling:
        return False
    held = _run.get()
    if held is not None:  # None: a physical plan, which has nothing to record
        held.relaxed = (reason, fit.budget_bytes)
        held.routed_bytes = fit.estimate_bytes
    return True


def admits_unconfirmed(fit: FullFrameFit | None, reason: str, *, readable: bool) -> bool:
    """Whether a linked job no estimate confirms a fit for is held whole: every table is one the
    engine can read itself, and a limit is known, so the notice can be made. Records it."""
    if not readable or (memory_limit() if fit is None else fit.host_limit_bytes) is None:
        return False
    held = _run.get()
    if held is not None:  # None: a physical plan, which has nothing to record
        held.relaxed = (reason, None if fit is None else fit.budget_bytes)
        held.routed_bytes = None if fit is None else fit.estimate_bytes
        held.alone = True
    return True


def never_below_routed(need: int | None) -> int | None:
    """An admitted job's notice says no less than the price routing judged it by."""
    held = _run.get()
    if held is None or held.routed_bytes is None:
        return need
    return held.routed_bytes if need is None else max(need, held.routed_bytes)


def relaxed() -> bool:
    held = _run.get()
    return held is not None and held.relaxed is not None


def proven_floor(sources: Mapping[str, object]) -> int | None:
    """The bytes these sources certainly hold, from facts already known."""
    from decoy_engine.execution.pipeline._resident_bytes import (
        caller_table_spec,
        lazy_spec,
        lower_bound_bytes,
    )
    from decoy_engine.execution.pipeline._sequential_fit import known_footer

    specs = []
    for source in sources.values():
        if isinstance(source, pa.Table):
            specs.append(caller_table_spec(source))
        elif (footer := known_footer(source)) is not None:
            specs.append(lazy_spec(*footer))
    return lower_bound_bytes(specs) if specs else None


def refuse_over_floor(bound: int | None, *, reason: str, budget_bytes: int | None) -> None:
    """Refuse a job whose proven bytes are over the limit, before they are read."""
    from decoy_engine.execution._errors import PricedCapacity, fk_capacity_refusal
    from decoy_engine.execution.out_of_core import resolve_budget

    limit = memory_limit()
    if bound is None or limit is None or bound <= limit[0]:
        return
    budget_bytes = resolve_budget(budget_bytes).budget_bytes
    raise fk_capacity_refusal(
        PricedCapacity(bound, bound, budget_bytes, limit[0], "floor"),
        sequential_reason=reason,
        ooc_code=None,
    )


def require_floor(sources: Mapping[str, object]) -> None:
    """The floor of a job the router has admitted with a notice."""
    held = _run.get()
    if held is not None and held.relaxed is not None:
        reason, budget = held.relaxed
        if held.alone:  # the largest input by itself: a sum depends on the order of the reads
            bound = max((proven_floor({n: s}) or 0 for n, s in sources.items()), default=None)
        else:
            bound = proven_floor(sources)
        refuse_over_floor(bound, reason=reason, budget_bytes=budget)


def consider_fallback(
    need: int | None,
    sources: Mapping[str, object],
    *,
    reason: str | None,
    budget_bytes: int | None,
    input_shrinks: bool,
) -> None:
    """The floor and the notice before the resident fallback reads its tables whole.

    The router has not run yet, so this refuses only what the router is certain to refuse: a
    linked job that must hold its tables (`reason`) and whose estimate cannot fit. Every estimate
    of those tables is at least their proven bytes. Proven bytes over the limit are therefore over
    any budget within the limit, and over a larger budget that the banded bytes reach. A transform
    can shrink what routing judges (`input_shrinks`), so then the raw bytes refuse nothing here.
    """
    from decoy_engine.execution._mem_estimate import K_CALIBRATION_ERROR_BAND
    from decoy_engine.execution.out_of_core import resolve_budget

    if reason is None:
        consider(need)
        return
    budget = resolve_budget(budget_bytes).budget_bytes
    banded = 1 + K_CALIBRATION_ERROR_BAND
    bound, limit = proven_floor(sources), memory_limit()
    if not input_shrinks and bound is not None and limit is not None:
        if budget <= limit[0] or bound * banded >= budget:
            refuse_over_floor(bound, reason=reason, budget_bytes=budget)
    consider(need, always=need is not None and need * banded >= budget)


def _with_widths(spec: TableSizeSpec) -> TableSizeSpec:
    """`spec` with each column nothing could size priced at `UNKNOWN_WIDTH_BYTES`."""
    from decoy_engine.execution._mem_estimate import ColumnSizeSpec

    columns = tuple(
        ColumnSizeSpec(name=c.name, dtype="object", string_width_bytes=UNKNOWN_WIDTH_BYTES)
        if c.unpriceable
        else c
        for c in spec.columns
    )
    return replace(spec, columns=columns)


def price_bytes(
    profile: Profile,
    table_kinds: Mapping[str, str],
    sources: Mapping[str, Any],
    path: str,
    *,
    prepared: frozenset[str] = frozenset(),
) -> int | None:
    """The size model's peak for the mask tables on `path`, or `None` when a width is unknown."""
    from decoy_engine.execution._mem_estimate import estimate_peak_bytes
    from decoy_engine.execution._mem_estimate_arrow import (
        column_arrow_types,
        source_nullable_columns,
    )
    from decoy_engine.execution._mem_estimate_schema import (
        table_size_spec_from_profile,
        table_size_spec_from_table,
    )
    from decoy_engine.execution.pipeline._sequential_fit import known_footer
    from decoy_engine.profile._readers import LazySource

    specs = []
    for table in profile.tables:
        if table_kinds.get(table.name) != "mask":
            continue
        source = sources.get(table.name)
        if table.name in prepared:  # priced from its real columns, as routing prices it
            specs.append(table_size_spec_from_table(table.name, source))
            continue
        # A lazy table gives its types only from facts already known: the notice reads nothing.
        if isinstance(source, LazySource) and known_footer(source) is None:
            source = None
        specs.append(
            table_size_spec_from_profile(
                table,
                declared_widths={
                    c.name: c.avg_length for c in table.columns if c.avg_length is not None
                },
                arrow_types=column_arrow_types(source, table),
                masked_columns=source_nullable_columns(source),
            )
        )
    if not specs:
        return None
    return estimate_peak_bytes([_with_widths(s) for s in specs], path).estimated_bytes  # type: ignore[arg-type]


def memory_limit() -> tuple[int, bool] | None:
    """The limit in bytes and whether it is a container's, or `None` when neither is readable."""
    from decoy_engine.execution.out_of_core import _budget
    from decoy_engine.execution.pipeline._resident_fit import kill_ceiling

    limit = kill_ceiling()
    if limit is None:
        return None
    return limit, _budget.detect_cgroup_memory_limit_bytes() is not None


def consider(need: int | None, *, always: bool = False, early: bool = False) -> None:
    """Record what a holding job may need, and send the run's notice when it may not fit.

    Each known price replaces the assessment until the notice is out, so the notice shows the
    price that led to it. `always` is an admission that the routing used to refuse. `early` is a
    price taken before the route was known: if it sends the notice, the next price, which is the
    route's, replaces it in the record. The user gets one line either way.
    """
    held = _run.get()
    if held is None:
        return
    if held.sent:
        if held.early and need is not None and held.assessment is not None:
            held.early, held.assessment = False, replace(held.assessment, need_bytes=need)
        return
    if need is not None and (limit := memory_limit()) is not None:
        held.assessment = MemoryAssessment(need, *limit)
    found = held.assessment
    if found is None or not (always or found.need_bytes * NOTICE_FACTOR > found.limit_bytes):
        return
    held.sent, held.early = True, early
    code = reasons.route.MEMORY_MAY_NOT_FIT
    get_active_channel().warning(
        code,
        reason=ReasonRecord.for_reason(
            ("route", code),
            phase=Phase.RESOLVE,
            context=ReasonContext.build(counts=found.counts()),
        ),
    )


class AnySink:
    """Stands for the sink a caller has not named, to ask the output-mode decision about one."""

    def write(self, table: str, data: pa.Table) -> None:
        raise NotImplementedError

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        raise NotImplementedError

    def commit(self) -> object:
        raise NotImplementedError

    def abort(self) -> None:
        raise NotImplementedError


def holding_path(ctx: PipelineRunContext, decision: RouteDecision, sink: object) -> str | None:
    """The size model's path for a route that holds its data with `sink`, `None` for one that
    streams.

    Decided from the run's own route and output mode, not from the route name alone.
    """
    from decoy_engine.execution import _chunked_output_sink as output_sink

    if not ctx.has_mask_table or decision.route == "mixed" or decision.stream is not None:
        return None
    if decision.route == "sequential":
        return "sequential"
    if decision.route == "out_of_core":
        return "full_frame" if sink is None else None
    if decision.route_chunked or decision.split is not None:
        mode, _why = output_sink.decide_output_mode(
            sink=sink,
            dispatcher_enabled=ctx.chunked_dispatcher_enabled,
            config=ctx.config,
            fidelity_report=ctx.fidelity_report,
            post_validation=ctx.post_validation,
            split=decision.split,
            resident_names=tuple(n for n, k in ctx.table_kinds.items() if k == "mask"),
        )
        if mode == "streamed":
            return None
    return "full_frame"


def probe_can_change_due() -> bool:
    """Whether a pending measurement could change whether the notice is due. It never changes a
    price, so only a notice owed by an admission alone, under the threshold, can go."""
    held = _run.get()
    if held is None or not held.sent or held.assessment is None:
        return False
    return held.assessment.need_bytes * NOTICE_FACTOR <= held.assessment.limit_bytes


def sink_open() -> bool:
    """Whether the answer depends on a sink the call did not name."""
    held = _run.get()
    return held is not None and held.sink_open


def _depends_on_sink(ctx: PipelineRunContext, decision: RouteDecision, sink_lane: bool) -> bool:
    """Whether a run that names a sink could hold nothing where this one holds its data. A token
    vault takes no sink, so its answer never depends on one. `sink_lane` is a lane outside the
    route decision that a sink would open."""
    if ctx.sink is not None or ctx.vault_writer is not None:
        return False
    return holding_path(ctx, decision, None) is not None and (
        sink_lane or holding_path(ctx, decision, AnySink()) is None
    )


def consider_route(
    ctx: PipelineRunContext, decision: RouteDecision, *, sink_lane: bool = False
) -> RouteDecision:
    """`decision`, after the assessment of the route it names."""
    from decoy_engine.execution._transforms_admission import routing_profile

    path = holding_path(ctx, decision, ctx.sink)
    held = _run.get()
    if held is not None:
        held.sink_open = _depends_on_sink(ctx, decision, sink_lane)
    if relaxed():
        require_floor(ctx.caller_sources)
    if path is not None:
        profile = routing_profile(ctx.profile, ctx.caller_sources, ctx.prepared.prepared)
        need = price_bytes(
            profile, ctx.table_kinds, ctx.caller_sources, path, prepared=ctx.prepared.prepared
        )
        consider(never_below_routed(need), always=relaxed())
    return decision


def one_record_per_run(planner: Callable[..., Iterator[T]]) -> Callable[..., Iterator[T]]:
    """Give the planning generator, and everything it yields to, one notice record."""

    @wraps(planner)
    def scoped(*args: Any, **kwargs: Any) -> Iterator[T]:
        with notice_scope():
            yield from planner(*args, **kwargs)

    return scoped
