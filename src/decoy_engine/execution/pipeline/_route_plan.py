"""The route plan: what the engine decided before dispatch, built once from the `RouteDecision`.

The explain block (`quality_metrics["execution_plan"]`), the `route` progress event and the
`quality_metrics["route_plan"]` stamp all read this value, so none of them can name a route the
decision did not make. The chunk class (`ExecutionPlan.mode`) is a detail of the plan under its
own name, never the route. This module is the only writer of both metric blocks and the only
reader of the three decision fields that name a lane.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from decoy_engine._run_threads import run_native_threads
from decoy_engine.run_result._route_names import LANE_CHUNKED

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution._pipeline_context import PipelineRunContext, RouteDecision
    from decoy_engine.progress import ProgressChannel

__all__ = [
    "RoutePlan",
    "RouteTransition",
    "execute_planned_route",
    "final_lane",
    "initial_route_plan",
    "planned_lane",
    "stamp_route_plan",
]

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
    )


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


def execute_planned_route(
    ctx: PipelineRunContext,
    decision: RouteDecision,
    refusals: dict[Any, Any],
    progress: ProgressChannel,
    explain_plan: bool,
) -> ExecutionResult:
    """Plan, announce, run and stamp one decided route. `run_pipeline` calls this once."""
    # Local import: the dispatch module reads `planned_lane` from this one.
    from decoy_engine.execution import _pipeline_route_dispatch as dispatch

    plan = initial_route_plan(ctx, decision)
    dispatch.emit_route(progress, decision)
    with run_native_threads(ctx.native_threads):
        result = dispatch.execute_route(ctx, decision, refusals)
    stamp_route_plan(result.quality_metrics, plan, explain_plan=explain_plan)
    return result
