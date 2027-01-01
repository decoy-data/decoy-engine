"""ROA E3 round 2: `explain_pipeline` never starts the memory probe's isolated run.

The probe measures a job by running it in a child process, so a plan-only call must stop at the
shared probe boundary and say the route is unmeasured. `run_pipeline` still probes.
"""

from __future__ import annotations

import contextvars
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning, run_pipeline
from decoy_engine.execution import _probe, explain_pipeline
from decoy_engine.execution import out_of_core as ooc
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._mem_estimate import FullFrameFit
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import lower_bound_bytes, resident_spec
from decoy_engine.vault import vault_writer_for_config
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution._outside_memory_rule import refuse_as_outside_the_rule
from tests.unit.execution._transform_testkit import ENGINE_VERSION, fk_config, fk_tables
from tests.unit.execution.test_probe_routing import _fk_pure_mask_config, _fk_sources

pytestmark = pytest.mark.filterwarnings("ignore")


def _table() -> pa.Table:
    # Low cardinality: a near-unique column is a risk column, and a risk column skips the probe.
    return pa.table(
        {"s": [f"v{i % 5}" for i in range(400)], "n": pa.array([i % 7 for i in range(400)])}
    )


def _needs_a_probe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, table: pa.Table) -> Any:
    """A caller-table job whose resident-fit check is unverified, so it asks for a probe."""
    kill = lower_bound_bytes([resident_spec(table)]) * 20
    monkeypatch.setattr(ooc, "detect_effective_memory_bytes", lambda: kill)
    monkeypatch.setattr(rf, "_static_estimate", lambda ctx, names: rf.admission_ceiling_bytes(kill))
    path = support.write_source(table, tmp_path / "src.parquet")
    return support.make_cfg([support.redact_col("s"), support.pass_col("n")], path=path)


def test_explain_never_starts_the_isolated_probe_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    table = _table()
    cfg = _needs_a_probe(monkeypatch, tmp_path, table)

    started: list[str] = []

    def isolated_run(*_a: Any, **_k: Any) -> Any:
        # The router swallows an exception from a probe, so the call is recorded and asserted.
        started.append("isolated run")
        raise AssertionError("plan-only started the probe's isolated run")

    monkeypatch.setattr(_probe, "_run_one_probe", isolated_run)
    plan = explain_pipeline(cfg, {support.TABLE: table}, **support.run_kwargs(auto_chunk=False))
    assert started == []
    assert plan.probe_required is True


def test_a_plan_that_needs_no_probe_does_not_say_it_does(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    table = _table()
    cfg = support.make_cfg(
        [support.redact_col("s"), support.pass_col("n")],
        path=support.write_source(table, tmp_path / "src.parquet"),
    )
    plan = explain_pipeline(cfg, {support.TABLE: table}, **support.run_kwargs(auto_chunk=False))
    assert plan.probe_required is False


def test_run_pipeline_still_probes_in_the_same_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    table = _table()
    cfg = _needs_a_probe(monkeypatch, tmp_path, table)
    calls: list[str] = []

    def measure(*_a: Any, **_k: Any) -> Any:
        calls.append("probe run")
        return _probe.ProbeResult(conclusive=False, reason="stub")

    monkeypatch.setattr(_probe, "_run_one_probe", measure)
    support.run_full_frame(cfg, table)
    assert calls, "run_pipeline no longer reaches the probe"


# ROA E3 round 3: the deferred probe is an explicit, invocation-local fact, not ambient state.

_TIGHT = 64 * 1024 * 1024
_FK_REJECT = "fk_full_frame_oom_risk_rejected"


def _fk_kwargs(**extra: Any) -> dict[str, Any]:
    # A fidelity report needs every output resident, so no bounded route applies and a measured
    # fit is the only thing that can admit full-frame.
    return {
        "engine_version": "0.1.0",
        "out_of_core_budget_bytes": _TIGHT,
        "fidelity_report": True,
        **extra,
    }


def _fk_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    # Small enough that a measured peak can sit above the raw-bytes floor and inside the budget,
    # large enough that the static estimate does not confirm a fit.
    cfg = _fk_pure_mask_config(tmp_path, n=50_000)
    return cfg, _fk_sources(cfg)


def _stub_points(
    monkeypatch: pytest.MonkeyPatch, peak_at_target: int | None
) -> list[tuple[Any, ...]]:
    """Stand in for one probe point and record each call. `None` is an inconclusive probe.

    The two points lie on a line through the origin, so the extrapolated peak at the reference
    table's row count is exactly `peak_at_target`. The primitive and `probe_fits` stay live."""
    calls: list[tuple[Any, ...]] = []

    def one_point(config: Any, sources: Any, **kw: Any) -> Any:
        calls.append((config, sources, kw["fraction"]))
        if peak_at_target is None:
            return _probe.ProbeResult(conclusive=False, reason="stub inconclusive")
        target = sources[kw["reference_table"]].num_rows
        rows = round(kw["fraction"] * 1000)  # distinct and increasing, even for a tiny table
        return _probe.ProbePoint(rows=rows, peak_bytes=round(peak_at_target * rows / target))

    monkeypatch.setattr(_probe, "_run_one_probe", one_point)
    return calls


def _budget(budget_arg: int) -> int:
    return ooc.resolve_budget(budget_arg).budget_bytes


def test_fk_deferred_explain_plans_provisional_full_frame_and_runs_no_point(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg, sources = _fk_job(tmp_path)
    calls = _stub_points(monkeypatch, None)
    plan = explain_pipeline(cfg, sources, **_fk_kwargs())
    assert calls == []
    assert (plan.route, plan.route_reason, plan.probe_required) == (
        "full_frame",
        "fidelity_report_requested",
        True,
    )


@pytest.mark.parametrize(
    ("peak_factor", "expected"),
    [(0.5, "fit"), (2.0, "non_fit"), (None, "inconclusive")],
)
def test_a_matched_real_run_measures_and_decides_on_its_own(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, peak_factor: float | None, expected: str
) -> None:
    cfg, sources = _fk_job(tmp_path)
    budget = _budget(_TIGHT)
    peak = None if peak_factor is None else round(budget * peak_factor)
    calls = _stub_points(monkeypatch, peak)
    if expected == "non_fit":
        # Only a measured peak far over the limit refuses a checked job.
        monkeypatch.setattr(ooc, "detect_effective_memory_bytes", lambda: budget // 2)
        refuse_as_outside_the_rule(monkeypatch)
    if expected != "non_fit":
        result = run_pipeline(cfg, sources, **_fk_kwargs())
        execution = result.quality_metrics["execution"]
        assert (execution["execution_mode"], execution["route_reason"]) == (
            "full_frame",
            "probe_recovered_full_frame" if expected == "fit" else "fidelity_report_requested",
        )
        assert ("memory_notice" in result.quality_metrics) is (expected == "inconclusive")
    else:
        with pytest.raises(ExecutionError) as refused:
            run_pipeline(cfg, sources, **_fk_kwargs())
        assert refused.value.code == _FK_REJECT
    # An inconclusive first point ends the probe.
    assert len(calls) == (1 if expected == "inconclusive" else 2)


def test_callback_context_real_run_still_measures(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A callback that captures its context during explain must not carry plan-only mode into a
    run started in that copy after explain returned."""
    table = _table()
    cfg = _needs_a_probe(monkeypatch, tmp_path, table)
    calls = _stub_points(monkeypatch, None)
    captured: list[contextvars.Context] = []

    class Capture:
        def on_event(self, event: Any) -> None:
            if not captured:
                captured.append(contextvars.copy_context())

    kwargs = support.run_kwargs(auto_chunk=False)
    plan = explain_pipeline(cfg, {support.TABLE: table}, progress=Capture(), **kwargs)
    assert captured, "the progress callback never ran, so the copied context proves nothing"
    assert plan.probe_required is True
    assert calls == []
    captured[0].run(run_pipeline, cfg, {support.TABLE: table}, **kwargs)
    assert len(calls) > 0


def test_fk_deferred_explain_on_a_prepared_transform_job_plans_provisional_full_frame(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg, sources = _prepared_job(monkeypatch, tmp_path)
    calls = _stub_points(monkeypatch, None)
    plan = explain_pipeline(cfg, sources, **_prepared_kwargs())
    assert calls == []
    assert (plan.route, plan.route_reason, plan.probe_required) == (
        "full_frame",
        "fidelity_report_requested",
        True,
    )
    # The measured control reaches the point on the prepared inputs, transforms cleared.
    calls = _stub_points(monkeypatch, round(_budget(1 << 30) * 0.5))
    result = run_pipeline(cfg, sources, **_prepared_kwargs())
    assert result.quality_metrics["execution"]["route_reason"] == "probe_recovered_full_frame"
    assert len(calls) == 2
    assert all(not t["transforms"] for t in calls[0][0]["tables"])


def test_a_bounded_eligible_fk_twin_keeps_its_route_and_still_reports_the_deferred_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg, sources = _fk_job(tmp_path)
    kwargs = _fk_kwargs(fidelity_report=False)
    calls = _stub_points(monkeypatch, round(_budget(_TIGHT) * 0.5))
    plan = explain_pipeline(cfg, sources, **kwargs)
    assert calls == []
    assert (plan.route, plan.route_reason, plan.probe_required) == (
        "sequential",
        "pure_mask_fk",
        True,
    )
    result = run_pipeline(cfg, sources, **kwargs)
    execution = result.quality_metrics["execution"]
    assert (execution["execution_mode"], execution["route_reason"]) == (
        "sequential",
        "pure_mask_fk",
    )
    assert len(calls) == 2


def test_a_static_fit_control_needs_no_probe(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg, sources = _fk_job(tmp_path)
    calls = _stub_points(monkeypatch, None)
    plan = explain_pipeline(cfg, sources, engine_version="0.1.0", fidelity_report=True)
    assert calls == []
    assert plan.probe_required is False


@pytest.mark.parametrize("case", ["recovery_off", "uniqueness_risk"])
def test_a_definite_refusal_is_raised_by_both_entries_without_a_point(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, case: str
) -> None:
    cfg, sources = _fk_job(tmp_path)
    calls = _stub_points(monkeypatch, round(_budget(_TIGHT) * 0.5))
    refuse_as_outside_the_rule(monkeypatch)
    cfg["tables"][0]["columns"][0]["vault"] = True
    extra: dict[str, Any] = {"vault_writer": vault_writer_for_config(cfg)}
    if case == "recovery_off":
        extra["tuning"] = RunTuning(probe_routing=False)
    else:
        monkeypatch.setattr(
            _probe, "uniqueness_saturation_risk", lambda *a, **k: (("parent", "id"),)
        )
    for entry in (explain_pipeline, run_pipeline):
        with pytest.raises(ExecutionError) as refused:
            entry(cfg, sources, **_fk_kwargs(**extra))
        assert refused.value.code == _FK_REJECT
    assert calls == []


def _prepared_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A transform-bearing FK job whose tables are all prepared, with the static fit denied and no
    uniqueness risk."""
    parent, child = fk_tables(40)
    cfg = fk_config(
        tmp_path,
        parent,
        child,
        parent_transforms=[{"op": "filter", "expression": "n >= 30"}],
        child_transforms=[{"op": "filter", "expression": "qty > 70"}],
    )
    monkeypatch.setattr(
        "decoy_engine.execution._mem_estimate.fit_verdict",
        lambda *a, **k: FullFrameFit(False, 1, 2, 3),
        raising=True,
    )
    # A 40-row table reads as saturated, which the primitive treats as no measurable probe.
    monkeypatch.setattr(_probe, "uniqueness_saturation_risk", lambda *a, **k: ())
    return cfg, {"parent": parent, "child": child}


def _prepared_kwargs() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "out_of_core_budget_bytes": 1 << 30,
        "fidelity_report": True,
    }
