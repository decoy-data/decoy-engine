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

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import TYPE_CHECKING, Any, Final, TypeVar

from decoy_engine import reasons
from decoy_engine.progress import get_active_channel
from decoy_engine.reasons import Phase, ReasonContext, ReasonRecord

if TYPE_CHECKING:
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.profile import Profile

T = TypeVar("T")

# The size model runs 2 to 3.5 times above the measured peak at one million rows, so the notice
# starts where the expected use is about half to four fifths of the limit.
NOTICE_FACTOR: Final = 0.6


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


_run: ContextVar[_Run | None] = ContextVar("decoy_memory_notice", default=None)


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


def price_bytes(
    profile: Profile, table_kinds: Mapping[str, str], sources: Mapping[str, Any], path: str
) -> int | None:
    """The size model's peak for the mask tables on `path`, or `None` when a width is unknown."""
    from decoy_engine.execution._mem_estimate import estimate_peak_bytes
    from decoy_engine.execution._mem_estimate_arrow import (
        column_arrow_types,
        source_nullable_columns,
    )
    from decoy_engine.execution._mem_estimate_schema import table_size_spec_from_profile
    from decoy_engine.execution.pipeline._sequential_fit import known_footer
    from decoy_engine.profile._readers import LazySource

    specs = []
    for table in profile.tables:
        if table_kinds.get(table.name) != "mask":
            continue
        source = sources.get(table.name)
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
    return estimate_peak_bytes(specs, path).estimated_bytes  # type: ignore[arg-type]


def memory_limit() -> tuple[int, bool] | None:
    """The limit in bytes and whether it is a container's, or `None` when neither is readable."""
    from decoy_engine.execution.out_of_core import _budget
    from decoy_engine.execution.pipeline._resident_fit import kill_ceiling

    limit = kill_ceiling()
    if limit is None:
        return None
    return limit, _budget.detect_cgroup_memory_limit_bytes() is not None


def consider(need: int | None, *, always: bool = False) -> None:
    """Record what a holding job may need, and send the run's notice when it may not fit.

    The first priced holding phase is the run's assessment. `always` is an admission that the
    routing used to refuse.
    """
    held = _run.get()
    if held is None or held.sent:
        return
    if held.assessment is None and need is not None and (limit := memory_limit()) is not None:
        held.assessment = MemoryAssessment(need, *limit)
    found = held.assessment
    if found is None or not (always or found.need_bytes * NOTICE_FACTOR > found.limit_bytes):
        return
    held.sent = True
    code = reasons.route.MEMORY_MAY_NOT_FIT
    get_active_channel().warning(
        code,
        reason=ReasonRecord.for_reason(
            ("route", code),
            phase=Phase.RESOLVE,
            context=ReasonContext.build(counts=found.counts()),
        ),
    )


def holding_path(ctx: PipelineRunContext, decision: RouteDecision) -> str | None:
    """The size model's path for a route that holds its data, `None` for one that streams.

    Decided from the run's own route and output mode, not from the route name alone.
    """
    from decoy_engine.execution import _chunked_output_sink as output_sink

    if not ctx.has_mask_table or decision.route == "mixed" or decision.stream is not None:
        return None
    if decision.route == "sequential":
        return "sequential"
    if decision.route == "out_of_core":
        return "full_frame" if ctx.sink is None else None
    if decision.route_chunked or decision.split is not None:
        mode, _why = output_sink.decide_output_mode(
            sink=ctx.sink,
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


def consider_route(ctx: PipelineRunContext, decision: RouteDecision) -> RouteDecision:
    """`decision`, after the assessment of the route it names."""
    from decoy_engine.execution._transforms_admission import routing_profile

    path = holding_path(ctx, decision)
    if path is not None:
        profile = routing_profile(ctx.profile, ctx.caller_sources, ctx.prepared.prepared)
        consider(price_bytes(profile, ctx.table_kinds, ctx.caller_sources, path))
    return decision


def one_record_per_run(planner: Callable[..., Iterator[T]]) -> Callable[..., Iterator[T]]:
    """Give the planning generator, and everything it yields to, one notice record."""

    @wraps(planner)
    def scoped(*args: Any, **kwargs: Any) -> Iterator[T]:
        with notice_scope():
            yield from planner(*args, **kwargs)

    return scoped
