"""ROA E1: the explain block, the route event and the plan stamp come from one route plan.

Plan: docs/plans/2026-12-14-route-output-agree.md, slice E1. Every case runs the public
`run_pipeline`. The planner's chunk class is a field named `chunk_class`; it is never the route.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.execution import _planner, run_pipeline
from decoy_engine.execution.pipeline._route_plan import final_lane
from decoy_engine.execution.pipeline._route_summary import route_summary
from decoy_engine.profile._readers import LazySource
from decoy_engine.run_result import route_name
from decoy_engine.run_result._build import _route as run_record_route
from tests._routing_overrides import override_routing
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution import _r3_scenarios as sc
from tests.unit.execution.run_stream import _support as rs

pytestmark = pytest.mark.filterwarnings("ignore")

EXPLAIN_KEYS = {"route", "route_reason", "lane", "chunk_class", "chunk_class_reason", "rejections"}


class Recorder:
    """A progress sink that keeps the events of a run."""

    def __init__(self) -> None:
        self.events: list[Any] = []

    def on_event(self, event: Any) -> None:
        self.events.append(event)

    def route_events(self) -> list[Any]:
        return [e for e in self.events if getattr(e, "kind", None) == "route"]


def _run(cfg: dict[str, Any], sources: Any, **kw: Any) -> tuple[Any, Recorder]:
    recorder = Recorder()
    kw.setdefault("native_threads", 1)
    kw.setdefault("explain_plan", True)
    kw.setdefault("engine_version", sc.ENGINE_VERSION)
    result = run_pipeline(cfg, sources, progress=recorder, **kw)
    return result, recorder


def _seq_fk(tmp: Path) -> tuple[Any, Recorder]:
    cfg, tables = sc.fk_job(tmp)
    with override_routing(byte_estimate=False):
        return _run(cfg, tables, out_of_core_threshold_rows=1_000)


def _ooc_fk(tmp: Path) -> tuple[Any, Recorder]:
    cfg, tables = sc.fk_job(tmp)
    with override_routing(byte_estimate=False):
        return _run(cfg, tables, out_of_core_threshold_rows=10)


def _single_chunked(tmp: Path) -> tuple[Any, Recorder]:
    cfg, table = sc.single_table(tmp)
    with override_routing(byte_estimate=False):
        return _run(
            cfg,
            {"t": table},
            auto_chunk_threshold_rows=10,
            chunk_size_rows=8,
            tuning=RunTuning(chunked_dispatcher=False),
        )


def _multi_full_frame(tmp: Path) -> tuple[Any, Recorder]:
    cfg, tables = sc.two_tables(tmp)
    return _run(cfg, tables)


def _generate_and_mask(tmp: Path) -> tuple[Any, Recorder]:
    cfg, tables = sc.generate_plus_mask(tmp)
    return _run(cfg, tables)


# (builder, route, lane, chunk_class, job_type)
SHAPES: list[tuple[Callable[[Path], tuple[Any, Recorder]], str, str | None, str | None, str]] = [
    (_seq_fk, "sequential", None, "pandas_fallback", "mask"),
    (_ooc_fk, "out_of_core", None, None, "mask"),
    (_single_chunked, "full_frame", "chunked", "chunked", "mask"),
    (_multi_full_frame, "full_frame", None, None, "mask"),
    (_generate_and_mask, "full_frame", None, None, "both"),
]


@pytest.mark.parametrize(
    ("build", "route", "lane", "chunk_class", "job_type"),
    SHAPES,
    ids=["sequential_fk", "out_of_core_fk", "single_chunked", "multi_full_frame", "generate_mask"],
)
def test_the_explain_block_names_the_route_that_ran(
    tmp_path: Path,
    build: Callable[[Path], tuple[Any, Recorder]],
    route: str,
    lane: str | None,
    chunk_class: str | None,
    job_type: str,
) -> None:
    result, recorder = build(tmp_path)
    metrics = result.quality_metrics
    block = metrics["execution_plan"]
    assert set(block) >= EXPLAIN_KEYS
    assert "mode" not in block
    assert "reason" not in block
    assert block["route"] == metrics["execution"]["execution_mode"] == route
    assert block["lane"] == lane
    if chunk_class is not None:
        assert block["chunk_class"] == chunk_class
    assert block["chunk_class"] in {None, *_planner.EXECUTION_MODES}
    plan = metrics["route_plan"]
    assert (plan["route"], plan["lane"], plan["job_type"]) == (route, lane, job_type)
    assert plan["route_reason"] == block["route_reason"] == metrics["execution"]["route_reason"]
    assert plan["transitions"] == []
    (event,) = recorder.route_events()
    assert (event.route, event.lane) == (route, lane)


def test_the_sequential_fk_job_reports_the_chunk_class_apart_from_the_route(
    tmp_path: Path,
) -> None:
    result, _ = _seq_fk(tmp_path)
    block = result.quality_metrics["execution_plan"]
    assert (block["route"], block["chunk_class"]) == ("sequential", "pandas_fallback")


@pytest.mark.parametrize("mode", ["full_frame", "sequential", "out_of_core"])
def test_each_forced_execution_mode_is_the_planned_route(tmp_path: Path, mode: str) -> None:
    if mode == "full_frame":
        cfg, table = sc.single_table(tmp_path)
        sources: Any = {"t": table}
    else:
        cfg, sources = sc.fk_job(tmp_path)
    result, recorder = _run(cfg, sources, execution_mode=mode)
    metrics = result.quality_metrics
    assert metrics["execution_plan"]["route"] == mode
    assert metrics["route_plan"]["route"] == mode
    assert metrics["execution"]["execution_mode"] == mode
    (event,) = recorder.route_events()
    assert event.route == mode
    assert event.lane in (None, "chunked")


def test_the_route_plan_is_stamped_on_a_run_without_explain(tmp_path: Path) -> None:
    cfg, table = sc.single_table(tmp_path)
    result, _ = _run(cfg, {"t": table}, explain_plan=False)
    metrics = result.quality_metrics
    assert "execution_plan" not in metrics
    assert set(metrics["route_plan"]) == {
        "job_type",
        "route",
        "route_reason",
        "lane",
        "transitions",
    }


def test_the_route_event_of_a_sequential_job_carries_no_chunk_class(tmp_path: Path) -> None:
    """Main sent the planner mode (`pandas_fallback`) as the lane."""
    _, recorder = _seq_fk(tmp_path)
    (event,) = recorder.route_events()
    assert event.route == "sequential"
    assert event.lane is None


# -- the lane comes from the whole decision ----------------------------------------------------


def _three_tables(tmp_path: Path, rows: int = mt.BIG) -> tuple[dict[str, Any], dict[str, Any]]:
    specs = {
        name: ([support.redact_col("r")], pa.table({"r": [f"{name}{i}" for i in range(rows)]}))
        for name in ("a", "b", "c")
    }
    return mt.build_job(tmp_path, specs)


def _assert_chunked_everywhere(result: Any, recorder: Recorder) -> None:
    metrics = result.quality_metrics
    plan = metrics["route_plan"]
    assert plan["lane"] == "chunked"
    assert metrics["execution_plan"]["lane"] == "chunked"
    (event,) = recorder.route_events()
    assert event.lane == "chunked"
    view = route_summary(metrics)
    assert route_name(plan["route"], plan["lane"]) == "chunked"
    assert route_name(view.route) == "chunked"
    assert run_record_route(view, False, None, None).execution_mode == "chunked"
    assert final_lane(metrics) == "chunked"


def test_a_stream_run_of_three_tables_plans_the_chunked_lane(tmp_path: Path) -> None:
    cfg, resident = _three_tables(tmp_path)
    lazy = {n: LazySource(tmp_path / f"{n}.parquet") for n in resident}
    sink, _ = rs.real_sink(tmp_path)
    recorder = Recorder()
    result = run_pipeline(
        cfg,
        sources=lazy,
        sink=sink,
        engine_version=sc.ENGINE_VERSION,
        execution_mode="stream",
        explain_plan=True,
        chunk_size_rows=5,
        native_threads=1,
        progress=recorder,
    )
    _assert_chunked_everywhere(result, recorder)


def test_an_auto_split_run_plans_the_chunked_lane(tmp_path: Path) -> None:
    """Three tables over the threshold: `route_chunked` is False, the split dispatches."""
    cfg, sources = _three_tables(tmp_path)
    result, recorder = _run(cfg, sources, **mt.kw(native_threads=1, explain_plan=True))
    assert result.quality_metrics["auto_chunk"]["lane"] is not None
    _assert_chunked_everywhere(result, recorder)


def test_a_job_below_the_threshold_plans_no_lane(tmp_path: Path) -> None:
    cfg, sources = _three_tables(tmp_path, rows=3)
    result, recorder = _run(cfg, sources, **mt.kw(native_threads=1, explain_plan=True))
    assert result.quality_metrics["route_plan"]["lane"] is None
    (event,) = recorder.route_events()
    assert event.lane is None
    assert final_lane(result.quality_metrics) is None
