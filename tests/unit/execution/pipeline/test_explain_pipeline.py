"""ROA E3: `explain_pipeline` plans through the code a run plans through and starts no executor.

Plan: docs/plans/2026-12-14-route-output-agree.md, slice E3 and section 4.4. The stand-in sink is
B2 option A: the caller passes a sink of the kind the run would pass, and the engine never writes
to it.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import explain_pipeline as root_explain_pipeline
from decoy_engine.execution import (
    _pipeline_full_frame,
    _pipeline_mixed_route,
    _pipeline_route_dispatch,
    _pipeline_route_exec,
    _unified_slice,
    explain_pipeline,
    run_pipeline,
)
from decoy_engine.execution.pipeline import _subset_stage as stage_mod
from decoy_engine.execution.pipeline._route_plan import RoutePlan
from decoy_engine.profile._readers import LazySource
from decoy_engine.secret_providers import AdmissionScope
from tests._routing_overrides import override_routing
from tests.parity import _f2_mixed_support as f2
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution import _r3_scenarios as sc
from tests.unit.execution import _subset_run_support as sub
from tests.unit.execution.run_stream import _support as rs

pytestmark = pytest.mark.filterwarnings("ignore")

VERSION = sc.ENGINE_VERSION
Case = tuple[Any, Any, dict[str, Any]]


class StandInSink:
    """A `TransactionalSink` whose write path raises: planning must never reach it."""

    bounded_write_batches = True

    def __init__(self) -> None:
        self.calls: list[str] = []

    def write(self, table: str, data: pa.Table) -> None:
        self.calls.append("write")
        raise AssertionError("plan-only wrote a table")

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self.calls.append("write_batches")
        raise AssertionError("plan-only wrote batches")

    def commit(self) -> object:
        self.calls.append("commit")
        raise AssertionError("plan-only committed")

    def abort(self) -> None:
        return None


def _boom(name: str) -> Callable[..., Any]:
    def raiser(*_a: Any, **_k: Any) -> Any:
        raise AssertionError(f"plan-only reached {name}")

    return raiser


@contextmanager
def executors_fail(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every route executor, and the dispatch that calls them, raises when reached."""
    targets = [
        (_pipeline_route_dispatch, "execute_route"),
        (_pipeline_route_dispatch, "emit_route"),
        (_pipeline_route_exec, "run_sequential_route"),
        (_pipeline_route_exec, "run_out_of_core_route"),
        (_pipeline_route_exec, "run_mixed_route"),
        (_pipeline_mixed_route, "run_mixed_route"),
        (_pipeline_full_frame, "run_full_frame_route"),
        (_unified_slice, "maybe_run_unified_slice"),
    ]
    with monkeypatch.context() as patch:
        for module, name in targets:
            patch.setattr(module, name, _boom(name))
        yield


def _fk_sequential(tmp: Path) -> Case:
    cfg, tables = sc.fk_job(tmp)
    return cfg, tables, {"out_of_core_threshold_rows": 1_000}


def _fk_out_of_core(tmp: Path) -> Case:
    cfg, tables = sc.fk_job(tmp)
    return cfg, tables, {"out_of_core_threshold_rows": 10}


def _single_chunked(tmp: Path) -> Case:
    cfg, table = sc.single_table(tmp)
    chunked = {
        "auto_chunk_threshold_rows": 10,
        "chunk_size_rows": 8,
        "chunked_dispatcher_enabled": False,
    }
    return cfg, {"t": table}, chunked


def _multi_full_frame(tmp: Path) -> Case:
    cfg, tables = sc.two_tables(tmp)
    return cfg, tables, {}


def _generate_and_mask(tmp: Path) -> Case:
    cfg, tables = sc.generate_plus_mask(tmp)
    return cfg, tables, {}


def _three(tmp: Path, rows: int) -> tuple[Any, Any]:
    specs = {
        n: ([support.redact_col("r")], pa.table({"r": [f"{n}{i}" for i in range(rows)]}))
        for n in ("a", "b", "c")
    }
    return mt.build_job(tmp, specs)


def _kw() -> dict[str, Any]:
    """The multi-table routing keywords, without the engine version the tests pass themselves."""
    return {k: v for k, v in mt.kw().items() if k != "engine_version"}


def _split_chunked(tmp: Path) -> Case:
    cfg, tables = _three(tmp, mt.BIG)
    return cfg, tables, _kw()


def _below_threshold(tmp: Path) -> Case:
    cfg, tables = _three(tmp, 3)
    return cfg, tables, _kw()


# (builder, route, lane): the five shapes and the two lane cases of E1
SHAPES: list[tuple[Callable[[Path], Case], str, str | None]] = [
    (_fk_sequential, "sequential", None),
    (_fk_out_of_core, "out_of_core", None),
    (_single_chunked, "full_frame", "chunked"),
    (_multi_full_frame, "full_frame", None),
    (_generate_and_mask, "full_frame", None),
    (_split_chunked, "full_frame", "chunked"),
    (_below_threshold, "full_frame", None),
]
SHAPE_IDS = [
    "sequential_fk",
    "out_of_core_fk",
    "single_chunked",
    "multi_full_frame",
    "generate_mask",
    "split_chunked",
    "below_threshold",
]


@pytest.mark.parametrize(("build", "route", "lane"), SHAPES, ids=SHAPE_IDS)
def test_explain_plans_the_route_without_an_executor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    build: Callable[[Path], Case],
    route: str,
    lane: str | None,
) -> None:
    cfg, sources, kwargs = build(tmp_path)
    with override_routing(byte_estimate=False):
        with executors_fail(monkeypatch):
            plan = explain_pipeline(
                cfg, sources, engine_version=VERSION, native_threads=1, **kwargs
            )
        assert isinstance(plan, RoutePlan)
        assert (plan.route, plan.lane) == (route, lane)
        assert plan.transitions == ()
        # The control run: executors restored, the same inputs.
        result = run_pipeline(cfg, sources, engine_version=VERSION, native_threads=1, **kwargs)
    stamped = result.quality_metrics["route_plan"]
    assert stamped["route"] == plan.route
    assert stamped["route_reason"] == plan.route_reason
    assert stamped["lane"] == plan.lane
    assert stamped["job_type"] == plan.job_type


def test_the_executor_patches_bite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run, unlike a plan, reaches the patched dispatch, so the patches are not decoration."""
    cfg, sources, kwargs = _multi_full_frame(tmp_path)
    with executors_fail(monkeypatch):
        with pytest.raises(AssertionError, match="plan-only reached"):
            run_pipeline(cfg, sources, engine_version=VERSION, native_threads=1, **kwargs)


# -- the sink (B2 option A) -------------------------------------------------------------------


def _same_plan(plan: RoutePlan, result: Any) -> None:
    stamped = result.quality_metrics["route_plan"]
    assert (plan.route, plan.route_reason, plan.lane) == (
        stamped["route"],
        stamped["route_reason"],
        stamped["lane"],
    )


def test_a_stand_in_sink_plans_a_multi_table_stream_run(tmp_path: Path) -> None:
    cfg, resident = _three(tmp_path, mt.BIG)
    lazy = {n: LazySource(tmp_path / f"{n}.parquet") for n in resident}
    real, _ = rs.real_sink(tmp_path)
    kw: dict[str, Any] = {"execution_mode": "stream", "chunk_size_rows": 5, "native_threads": 1}
    stand_in = StandInSink()
    plan = explain_pipeline(cfg, lazy, sink=stand_in, engine_version=VERSION, **kw)
    result = run_pipeline(cfg, lazy, sink=real, engine_version=VERSION, **kw)
    _same_plan(plan, result)
    assert plan.lane == "chunked"
    assert stand_in.calls == []


def test_a_stand_in_sink_plans_a_single_table_stream_run(tmp_path: Path) -> None:
    cfg, source = rs.single_table_job(tmp_path, rs.two_column_table(40))
    real, _ = rs.real_sink(tmp_path)
    kw: dict[str, Any] = {"execution_mode": "stream", "chunk_size_rows": 8, "native_threads": 1}
    stand_in = StandInSink()
    sources = {support.TABLE: source}
    plan = explain_pipeline(cfg, sources, sink=stand_in, engine_version=VERSION, **kw)
    result = run_pipeline(cfg, sources, sink=real, engine_version=VERSION, **kw)
    _same_plan(plan, result)
    assert plan.lane == "chunked"
    assert stand_in.calls == []


def test_a_stand_in_sink_plans_a_sink_using_single_table_run(tmp_path: Path) -> None:
    cfg, table = sc.single_table(tmp_path)
    real, _ = rs.real_sink(tmp_path)
    kw: dict[str, Any] = {
        "auto_chunk_threshold_rows": 10,
        "chunk_size_rows": 8,
        "native_threads": 1,
    }
    stand_in = StandInSink()
    plan = explain_pipeline(cfg, {"t": table}, sink=stand_in, engine_version=VERSION, **kw)
    result = run_pipeline(cfg, {"t": table}, sink=real, engine_version=VERSION, **kw)
    _same_plan(plan, result)
    assert stand_in.calls == []


def test_a_stream_request_without_a_sink_raises_the_error_the_run_raises(tmp_path: Path) -> None:
    cfg, source = rs.single_table_job(tmp_path, rs.two_column_table(40))
    sources = {support.TABLE: source}
    kw: dict[str, Any] = {"execution_mode": "stream", "native_threads": 1}
    with pytest.raises(Exception) as run_err:
        run_pipeline(cfg, sources, engine_version=VERSION, **kw)
    with pytest.raises(type(run_err.value)) as plan_err:
        explain_pipeline(cfg, sources, engine_version=VERSION, **kw)
    assert str(plan_err.value) == str(run_err.value)


# -- the scopes (H1) --------------------------------------------------------------------------

# sha256 of the output tables and of the `subset` block of `sub.job`, captured on feat/roa-e1 (c4e64525) before the split, on the Dell and again on the Mac.
_MAIN_SUBSET_OUTPUT = "e59fe4cabf1eb47e77c50fc86fe5a93f441a6b15ea3a4779fb9efd8a17ba32e0"
_MAIN_SUBSET_BLOCK = "7bcd182b6d468dac220eba4649f2c760b42e10f3fbf7b0bce5dc2db8d86bd69f"


def _subset_fingerprint(result: Any) -> tuple[str, str]:
    """Digests of the output tables and of the `subset` block."""
    tables = hashlib.sha256()
    for name in sorted(result.outputs):
        rows = result.outputs[name].to_pydict()
        tables.update(f"{name}:{json.dumps(rows, sort_keys=True, default=str)}".encode())
    block = json.dumps(result.quality_metrics["subset"], sort_keys=True, default=str)
    return tables.hexdigest(), hashlib.sha256(block.encode()).hexdigest()


def test_a_subset_job_is_unchanged_by_the_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sub.VAR, "ab" * 32)
    cfg, data, _ = sub.job(tmp_path)
    result = run_pipeline(cfg, data, engine_version="roa-e3", native_threads=1)
    assert _subset_fingerprint(result) == (_MAIN_SUBSET_OUTPUT, _MAIN_SUBSET_BLOCK)


def _track_scopes(monkeypatch: pytest.MonkeyPatch) -> tuple[list[Any], list[Any]]:
    """`(entered, exited)` lists for the admission scope and the subset stage scope."""
    entered: list[Any] = []
    exited: list[Any] = []
    for cls in (AdmissionScope, stage_mod.SubsetStageScope):
        real_enter, real_exit = cls.__enter__, cls.__exit__

        def enter(self: Any, _real: Any = real_enter) -> Any:
            entered.append(self)
            return _real(self)

        def leave(self: Any, *exc: Any, _real: Any = real_exit) -> Any:
            exited.append(self)
            return _real(self, *exc)

        monkeypatch.setattr(cls, "__enter__", enter)
        monkeypatch.setattr(cls, "__exit__", leave)
    return entered, exited


def test_the_run_scopes_are_open_at_dispatch_and_closed_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sub.VAR, "ab" * 32)
    entered, exited = _track_scopes(monkeypatch)
    seen: dict[str, Any] = {}
    real_execute = _pipeline_route_dispatch.execute_route

    def spy(ctx: Any, decision: Any, refusals: Any) -> Any:
        seen["entered"] = len(entered)
        seen["closed_at_dispatch"] = [s for s in entered if s in exited]
        return real_execute(ctx, decision, refusals)

    monkeypatch.setattr(_pipeline_route_dispatch, "execute_route", spy)
    cfg, data, _ = sub.job(tmp_path)
    run_pipeline(cfg, data, engine_version="roa-e3", native_threads=1)
    assert seen["entered"] == 2  # the admission scope and the subset stage
    assert seen["closed_at_dispatch"] == []
    assert len(exited) == 2
    assert {id(s) for s in exited} == {id(s) for s in entered}


def test_explain_closes_every_scope_it_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sub.VAR, "ab" * 32)
    entered, exited = _track_scopes(monkeypatch)
    cfg, data, _ = sub.job(tmp_path)
    explain_pipeline(cfg, data, engine_version="roa-e3", native_threads=1)
    assert len(entered) == 2
    assert {id(s) for s in exited} == {id(s) for s in entered}


# -- a late transition (R5) -------------------------------------------------------------------

_DECLINE: list[dict[str, Any]] = [
    {"name": "tier", "type": "categorical", "categories": ["A", None], "weights": [0, 1]}
]


def _declining_mixed(tmp: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    child = f2.child_table(pa.array([str(i % 5) for i in range(40)], pa.string()))
    columns: list[dict[str, Any]] = [
        {"name": "id", "type": "sequence", "start": 0, "step": 1},
        *_DECLINE,
    ]
    cfg = f2.mixed_config(tmp, child, parent_columns=columns, parent_rows=40)
    kw = {**f2.LANE_KW, "key_provider": f2.key_provider(), "native_threads": 1}
    return cfg, {f2.CHILD: child}, kw


@f2.NEEDS_COMPANION
def test_a_generate_and_mask_job_that_declines_later_plans_mixed(tmp_path: Path) -> None:
    cfg, sources, kw = _declining_mixed(tmp_path)
    plan = explain_pipeline(cfg, sources, engine_version=f2.ENGINE_VERSION, **kw)
    result = run_pipeline(cfg, sources, engine_version=f2.ENGINE_VERSION, **kw)
    assert plan.route == "mixed"
    assert result.quality_metrics["route_plan"]["route"] == "mixed"
    assert result.quality_metrics["route_plan"]["route_reason"] == plan.route_reason


@f2.NEEDS_COMPANION
@pytest.mark.xfail(reason="needs E2 transitions", strict=True)
def test_the_late_decline_is_recorded_as_one_transition(tmp_path: Path) -> None:
    cfg, sources, kw = _declining_mixed(tmp_path)
    result = run_pipeline(cfg, sources, engine_version=f2.ENGINE_VERSION, **kw)
    (transition,) = result.quality_metrics["route_plan"]["transitions"]
    assert (transition["from_route"], transition["to_route"]) == ("mixed", "full_frame")
    assert transition["code"].startswith("mixed_runtime_declined")


# -- the signature ----------------------------------------------------------------------------


def test_explain_takes_exactly_the_parameters_of_run_pipeline() -> None:
    assert (
        inspect.signature(explain_pipeline).parameters == inspect.signature(run_pipeline).parameters
    )


def test_explain_pipeline_is_the_root_export() -> None:
    assert root_explain_pipeline is explain_pipeline
