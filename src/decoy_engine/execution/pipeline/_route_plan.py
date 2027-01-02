"""The route plan: what the engine decided before dispatch, built once from the `RouteDecision`.

The explain block (`quality_metrics["execution_plan"]`), the `route` progress event and the
`quality_metrics["route_plan"]` stamp all read this value, so none of them can name a route the
decision did not make. The chunk class (`ExecutionPlan.mode`) is a detail of the plan under its
own name, never the route. This module is the only writer of both metric blocks and the only
reader of the three decision fields that name a lane.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final

from decoy_engine import reasons
from decoy_engine._run_threads import run_native_threads
from decoy_engine.execution._operator_registry import NOT_OBSERVED
from decoy_engine.execution.pipeline._memory_notice import (
    assessment,
    sent_assessment,
    sink_open,
)
from decoy_engine.execution.pipeline._native_notice import with_line_length_notice
from decoy_engine.run_result import ROUTE_AUTO_CHUNK, ROUTE_NAMES, route_name
from decoy_engine.run_result._route_names import LANE_CHUNKED

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.execution.pipeline._plan_run import PlannedRun

__all__ = [
    "NATIVE_STATE_VOCABULARY",
    "RoutePlan",
    "RouteTransition",
    "completed_route_plan",
    "execute_planned_route",
    "final_lane",
    "initial_route_plan",
    "native_state",
    "planned_lane",
    "read_route_plan",
    "registered_reason_code",
    "route_label",
    "stamp_route_plan",
]

# Q2 option A (owner pending): `native_state` speaks the backend vocabulary. `"legacy"` is
# option B, the old `pandas | native | unified_slice` words, which `NativeState` now rejects, so it
# is a design alternative only: using it also needs a writer enum change.
NATIVE_STATE_VOCABULARY: str = "backend"

_TRANSITION_KEYS: Final = ("from_route", "to_route", "code")
# The layer-1 routes a plan can start on, with the chunked alias `route_summary` uses.
_PLAN_ROUTES: Final = ROUTE_NAMES | {ROUTE_AUTO_CHUNK}
# `backend_mix` as a reader says it: the engine's `compiled` is the word `native`.
_BACKEND_WORD: Final = {
    "compiled": "native",
    "arrow": "arrow",
    "mixed": "mixed",
    "python": "python",
    NOT_OBSERVED: "not observed",
}

# The declared-casting refusals noted while the route ran (`declared_casting._refusals.KEY`).
_REFUSALS_KEY = "declared_route_refusals"


@dataclass(frozen=True)
class RouteTransition:
    """One late change of route, with a registered route reason code."""

    from_route: str
    to_route: str
    code: str


@dataclass(frozen=True)
class RoutePlan:
    """The initial decision. Never rewritten: a later change is appended as a transition."""

    job_type: str  # "mask" | "generate" | "both"
    route: str  # the layer-1 route at decision time
    route_reason: str  # a registered route reason code
    lane: str | None  # `planned_lane(decision)`: "chunked" or None
    chunk_class: str | None  # `ExecutionPlan.mode`: a detail, never shown as the route
    chunk_class_reason: str | None  # `ExecutionPlan.reason` (existing planner text)
    rejections: Mapping[str, str] = field(default_factory=dict)  # `ExecutionPlan.rejections`
    transitions: tuple[RouteTransition, ...] = ()
    # Plan-only: a run with the same inputs would attempt a memory measurement, which a plan never
    # runs. The route above is the one chosen before measurement, so a job whose only chance of
    # admission is that measurement shows provisional `full_frame` with the reason that explains
    # the bounded routes, never `probe_recovered_full_frame`.
    probe_required: bool = False
    # What a job that holds its data may need, when it could be priced: `need_bytes`,
    # `limit_bytes` and `limit_is_container`.
    memory: Mapping[str, int] | None = None
    # Whether the run owes the memory notice. Provisional when `probe_required` is set.
    memory_notice_due: bool = False
    # The answer above may differ for the run: no `sink` was given and one could make the route
    # stream, or a measurement still to be run could lift the notice.
    memory_notice_provisional: bool = False


def planned_lane(decision: RouteDecision) -> str | None:
    """The lane the decision plans below the layer-1 route, read from the whole decision.

    ``"chunked"`` when the single-table lane is chosen, when a stream run is admitted, or when
    the multi-table split dispatches at least one table. No other code reads these fields to
    name a lane.
    """
    if decision.route_chunked or decision.stream is not None:
        return LANE_CHUNKED
    if decision.split is not None and decision.split.dispatched:
        return LANE_CHUNKED
    return None


def final_lane(quality_metrics: Mapping[str, Any]) -> str | None:
    """The lane that ran: ``"chunked"`` when the run recorded an auto-chunk lane, else ``None``.

    Every lane writer sets ``quality_metrics["auto_chunk"]["lane"]``."""
    block = quality_metrics.get("auto_chunk")
    lane = block.get("lane") if isinstance(block, Mapping) else None
    return None if lane is None else LANE_CHUNKED


def _job_type(ctx: PipelineRunContext) -> str:
    if ctx.has_generate_table and ctx.has_mask_table:
        return "both"
    return "generate" if ctx.has_generate_table else "mask"


def initial_route_plan(ctx: PipelineRunContext, decision: RouteDecision) -> RoutePlan:
    """The plan for ``decision``. It has no rule of its own and decides nothing."""
    chunk = decision.execution_plan_decision
    return RoutePlan(
        job_type=_job_type(ctx),
        route=decision.route,
        route_reason=decision.route_reason,
        lane=planned_lane(decision),
        chunk_class=None if chunk is None else chunk.mode,
        chunk_class_reason=None if chunk is None else chunk.reason,
        rejections={} if chunk is None else dict(chunk.rejections),
        transitions=(),
        memory=None if (held := assessment()) is None else held.counts(),
        memory_notice_due=sent_assessment() is not None,
        memory_notice_provisional=sink_open(),
    )


def completed_route_plan(plan: RoutePlan, quality_metrics: Mapping[str, Any]) -> RoutePlan:
    """``plan`` plus the late change the run recorded, as at most one transition.

    Compares the route the plan named with the route that ran, both through `route_name`, so a
    mixed fallback and a lane planned and not taken (or taken unplanned) are the same case. The
    initial fields are never rewritten: a new value is returned."""
    execution = quality_metrics.get("execution")
    if not isinstance(execution, Mapping) or not isinstance(
        mode := execution.get("execution_mode"), str
    ):
        return plan
    planned = route_name(plan.route, plan.lane)
    ran = route_name(mode, final_lane(quality_metrics))
    if planned == ran:
        return plan
    code = registered_reason_code(execution.get("route_reason")) or reasons.route.OTHER
    return replace(plan, transitions=(*plan.transitions, RouteTransition(planned, ran, code)))


def read_route_plan(quality_metrics: Mapping[str, Any]) -> RoutePlan | None:
    """The plan a run stamped under ``route_plan``, or None for a record that carries none.

    The one reader of the stamped block, as `stamp_route_plan` is its one writer. The planner's
    chunk fields are not stamped there, so they read as absent. A malformed transition entry
    reads as absent."""
    block = quality_metrics.get("route_plan")
    if not isinstance(block, Mapping) or not _known_route(block.get("route"), _PLAN_ROUTES):
        return None
    stamped_route_reason = block.get("route_reason")
    if not isinstance(stamped_route_reason, str):
        stamped_route_reason = ""
    lane, job = block.get("lane"), block.get("job_type")
    entries = block.get("transitions")
    found = [
        RouteTransition(*(e[k] for k in _TRANSITION_KEYS))
        for e in (entries if isinstance(entries, (list, tuple)) else ())
        if isinstance(e, Mapping) and _is_transition(e)
    ]
    return RoutePlan(
        job_type=job if isinstance(job, str) else "",
        route=block["route"],
        route_reason=stamped_route_reason,
        lane=LANE_CHUNKED if lane == LANE_CHUNKED else None,
        chunk_class=None,
        chunk_class_reason=None,
        transitions=tuple(found),
    )


def _is_transition(entry: Mapping[str, Any]) -> bool:
    """A stamped transition whose routes are route names and whose code is a registered code.

    The summary is public and reads any metrics mapping, so a stored entry is checked here
    rather than trusted: free text never reaches a label."""
    return (
        _known_route(entry.get("from_route"), ROUTE_NAMES)
        and _known_route(entry.get("to_route"), ROUTE_NAMES)
        and reasons.find("route", entry.get("code")) is not None
    )


def _known_route(value: object, names: frozenset[str]) -> bool:
    """A string in ``names``; a stored list or mapping is never looked up (it is unhashable)."""
    return isinstance(value, str) and value in names


def registered_reason_code(route_reason: object) -> str | None:
    """The registered route code at the front of a route reason, or None when it names none.

    The mixed fallback records ``mixed_runtime_declined:<decline>``: the suffix is free text for
    a reader of the run log, never a field. Writer and reader of a transition share this rule."""
    if not isinstance(route_reason, str):
        return None
    prefix = route_reason.partition(":")[0]
    return prefix if reasons.find("route", prefix) is not None else None


def route_label(
    final_route: str, backend_mix: str | None, transitions: Sequence[RouteTransition] = ()
) -> str:
    """The one line a reader shows for a run: the route that ran and the backend that ran on it.

    ``full_frame (native)``. With no backend evidence the backend part is left out, never
    guessed. A late change names the route the plan started on:
    ``full_frame (python), planned mixed: mixed_runtime_declined``."""
    word = _BACKEND_WORD.get(backend_mix) if backend_mix is not None else None
    label = final_route if word is None else f"{final_route} ({word})"
    if transitions:
        first = transitions[0]
        label = f"{label}, planned {first.from_route}: {transitions[-1].code}"
    return label


def native_state(
    backend_mix: str | None, compiled_kernel_ran: bool, unified_slice_ran: bool
) -> str | None:
    """The run-result ``native.state`` for the executed backends, or None with no evidence.

    Option A (default) reads `backend_mix` straight: `compiled` gives `native`. Option B keeps
    the old enum: `unified_slice` only when the slice ran on Arrow, `native` when a compiled
    kernel ran, else `pandas`."""
    if backend_mix is None or backend_mix == NOT_OBSERVED:
        return None
    if NATIVE_STATE_VOCABULARY == "backend":
        return _BACKEND_WORD[backend_mix]
    if backend_mix == "compiled" or (backend_mix == "mixed" and compiled_kernel_ran):
        return "native"
    return "unified_slice" if backend_mix == "arrow" and unified_slice_ran else "pandas"


def stamp_route_plan(
    quality_metrics: dict[str, Any], plan: RoutePlan, *, explain_plan: bool
) -> None:
    """Write ``route_plan`` on every run and ``execution_plan`` when explain was asked for.

    The one writer of both blocks. The explain block also carries the declared-route refusals the
    run noted under ``execution`` (none in a plan-only view, which notes nothing)."""
    quality_metrics["route_plan"] = {
        "job_type": plan.job_type,
        "route": plan.route,
        "route_reason": plan.route_reason,
        "lane": plan.lane,
        "transitions": [asdict(t) for t in plan.transitions],
    }
    if not explain_plan:
        return
    explain: dict[str, Any] = {
        "route": plan.route,
        "route_reason": plan.route_reason,
        "lane": plan.lane,
        "chunk_class": plan.chunk_class,
        "chunk_class_reason": plan.chunk_class_reason,
        "rejections": dict(plan.rejections),
    }
    execution = quality_metrics.get("execution")
    refusals = execution.get(_REFUSALS_KEY) if isinstance(execution, Mapping) else None
    if refusals:
        explain[_REFUSALS_KEY] = refusals
    quality_metrics["execution_plan"] = explain


def execute_planned_route(planned: PlannedRun, explain_plan: bool) -> ExecutionResult:
    """Announce, run and stamp the route a run planned. `run_pipeline` calls this once."""
    # Local import: the dispatch module reads `planned_lane` from this one.
    from decoy_engine.execution import _pipeline_route_dispatch as dispatch

    dispatch.emit_route(planned.progress, planned.decision)
    with run_native_threads(planned.ctx.native_threads):
        result = dispatch.execute_route(planned.ctx, planned.decision, planned.refusals)
    if (sent := sent_assessment()) is not None:
        result.quality_metrics["memory_notice"] = sent.counts()
    done = completed_route_plan(planned.plan, result.quality_metrics)
    stamp_route_plan(result.quality_metrics, done, explain_plan=explain_plan)
    if planned.table_ops is not None:
        result.quality_metrics["table_ops"] = planned.table_ops
    return with_line_length_notice(result)
