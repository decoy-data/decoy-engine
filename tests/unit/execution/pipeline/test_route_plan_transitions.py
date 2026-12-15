"""ROA E2: the plan records its late route changes as transitions.

Plan: docs/plans/2026-12-14-route-output-agree.md, slice E2. The initial `route` of the plan is
never rewritten. A change after dispatch is one `RouteTransition` with a registered code, so the
final route is `route_name(route, lane)` followed through the transitions.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution.pipeline._route_plan import (
    RoutePlan,
    RouteTransition,
    completed_route_plan,
    final_lane,
)
from decoy_engine.run_result import route_name
from tests.parity._f2_mixed_support import CHILD, child_table, mixed_config, run
from tests.unit.execution import _r3_scenarios as sc
from tests.unit.execution.pipeline.test_route_plan import _run

pytestmark = pytest.mark.filterwarnings("ignore")

KEYS = [str(i % 5) for i in range(40)]
ID = {"name": "id", "type": "sequence", "start": 0, "step": 1}
KIND = {"name": "kind", "type": "categorical", "categories": ["a", "b", "c"]}
ALL_NULL = {"name": "allnull", "type": "faker", "faker_type": "city", "null_probability": 1.0}


def final_route_of(plan: dict[str, Any]) -> str:
    """The route a `route_plan` block ends on: the last transition, else the initial route."""
    transitions = plan["transitions"]
    return transitions[-1]["to_route"] if transitions else route_name(plan["route"], plan["lane"])


def _mixed(tmp_path: Path, columns: list[dict[str, Any]]) -> Any:
    child = child_table(pa.array(KEYS, pa.string()))
    config = mixed_config(tmp_path, child, parent_columns=columns, parent_rows=5)
    return run(config, {CHILD: child})


def test_an_admitted_mixed_job_has_no_transition(tmp_path: Path) -> None:
    metrics = _mixed(tmp_path, [ID, KIND]).quality_metrics
    plan = metrics["route_plan"]
    assert (plan["route"], plan["transitions"]) == ("mixed", [])
    assert metrics["execution"]["execution_mode"] == "mixed" == final_route_of(plan)


def test_a_mixed_job_that_declines_after_generation_records_one_transition(
    tmp_path: Path,
) -> None:
    metrics = _mixed(tmp_path, [ID, ALL_NULL, KIND]).quality_metrics
    plan = metrics["route_plan"]
    assert metrics["execution"]["execution_mode"] == "full_frame"
    assert plan["route"] == "mixed"  # the initial decision is never rewritten
    assert plan["transitions"] == [
        {"from_route": "mixed", "to_route": "full_frame", "code": "mixed_runtime_declined"}
    ]
    assert final_route_of(plan) == metrics["execution"]["execution_mode"]
    assert reasons.find("route", plan["transitions"][0]["code"]) is not None


def test_a_job_with_no_late_change_has_no_transition(tmp_path: Path) -> None:
    cfg, table = sc.single_table(tmp_path)
    metrics = _run(cfg, {"t": table}, explain_plan=False)[0].quality_metrics
    assert metrics["route_plan"]["transitions"] == []
    assert final_route_of(metrics["route_plan"]) == metrics["execution"]["execution_mode"]


# -- the comparison itself: hand-built evidence ------------------------------------------------


def _plan(route: str = "full_frame", lane: str | None = None) -> RoutePlan:
    return RoutePlan(
        job_type="mask",
        route=route,
        route_reason="single_table",
        lane=lane,
        chunk_class=None,
        chunk_class_reason=None,
    )


def _metrics(mode: str, reason: str, lane: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"execution": {"execution_mode": mode, "route_reason": reason}}
    if lane is not None:
        out["auto_chunk"] = {"lane": lane}
    return out


def test_a_planned_lane_that_was_not_taken_is_one_transition() -> None:
    plan = _plan(lane="chunked")
    done = completed_route_plan(plan, _metrics("full_frame", reasons.route.CROSS_TABLE_CYCLE))
    assert done.transitions == (
        RouteTransition("chunked", "full_frame", reasons.route.CROSS_TABLE_CYCLE),
    )
    assert (done.route, done.lane) == ("full_frame", "chunked")


def test_a_lane_that_ran_without_being_planned_is_one_transition() -> None:
    done = completed_route_plan(_plan(), _metrics("full_frame", "single_table", lane="dispatcher"))
    assert [(t.from_route, t.to_route) for t in done.transitions] == [("full_frame", "chunked")]


def test_the_completed_plan_is_a_new_value_and_the_initial_one_is_untouched() -> None:
    plan = _plan("mixed")
    done = completed_route_plan(
        plan, _metrics("full_frame", f"{reasons.route.MIXED_RUNTIME_DECLINED}:some-decline")
    )
    assert plan.transitions == ()
    assert done is not plan
    assert (done.route, done.lane) == ("mixed", None)
    with pytest.raises(AttributeError):
        done.route = "full_frame"  # type: ignore[misc]


def test_a_composite_reason_gives_the_registered_prefix_only() -> None:
    reason = f"{reasons.route.MIXED_RUNTIME_DECLINED}:generation-shape-unsupported"
    (t,) = completed_route_plan(_plan("mixed"), _metrics("full_frame", reason)).transitions
    assert t.code == reasons.route.MIXED_RUNTIME_DECLINED
    assert ":" not in t.code


@pytest.mark.parametrize("reason", ["free text: with a colon", "not a code", None, 7])
def test_an_unregistered_reason_never_reaches_a_transition(reason: Any) -> None:
    (t,) = completed_route_plan(_plan("mixed"), _metrics("full_frame", reason)).transitions
    assert t.code == reasons.route.OTHER
    assert reasons.find("route", t.code) is not None


def test_no_execution_block_means_no_transition() -> None:
    assert completed_route_plan(_plan("mixed"), {}).transitions == ()


def test_the_final_lane_is_read_from_the_auto_chunk_block() -> None:
    assert final_lane(_metrics("full_frame", "x", lane="dispatcher")) == "chunked"
