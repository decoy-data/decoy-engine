"""The memory notice lifts one class of refusal and adds none; every entry agrees on it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning, reasons, run_pipeline
from decoy_engine.execution import (
    ExecutionError,
    _mem_estimate,
    _pipeline_routing,
    explain_pipeline,
)
from decoy_engine.execution._probe import ProbePoint, ProbeResult
from decoy_engine.execution.out_of_core import _budget
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.execution.pipeline import _memory_notice, _resident_fit
from decoy_engine.execution.pipeline.post_scan import _gate
from decoy_engine.profile import build_lazy_source
from decoy_engine.release import __version__
from tests.unit.execution._transform_testkit import fk_config, fk_tables
from tests.unit.execution.test_memory_notice import (  # noqa: F401 -- `_secret` is a fixture
    GIB,
    ROWS,
    Events,
    _ceiling,
    _linked,
    _secret,
    _small_machine,
)
from tests.unit.execution.test_probe_routing import _fk_pure_mask_config, _fk_sources

_BUDGET = 64 * 1024 * 1024
_REFUSED = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
_OVER = reasons.runtime.FK_INPUT_EXCEEDS_MEMORY
_TINY = 200_000  # a limit below the bytes the two footers prove
_WITHIN = 150_000  # a budget inside that limit, as the default budget is


def _lazy(config: dict[str, Any]) -> dict[str, Any]:
    return {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}


def test_the_fallback_refuses_nothing_the_row_rule_admits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With the byte estimate off, the row rule alone decides, and this job is under its threshold.
    config, _ = _linked(tmp_path, cycle=True)
    _ceiling(monkeypatch, _TINY)
    result = run_pipeline(
        config,
        _lazy(config),
        engine_version=__version__,
        tuning=RunTuning(resident_fallback=True, byte_estimate_routing=False),
    )
    assert result.outputs["c"].num_rows == ROWS


def test_a_proven_floor_refusal_names_its_own_reason_budget_and_figures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _ = _linked(tmp_path, cycle=False)
    _small_machine(monkeypatch, _TINY)
    cases: list[tuple[Any, str]] = []
    real = _pipeline_routing.fk_capacity_refusal
    from decoy_engine.execution import _errors

    def spy(case: Any, **kw: Any) -> Any:
        cases.append((case, kw["sequential_reason"]))
        return real(case, **kw)

    monkeypatch.setattr(_errors, "fk_capacity_refusal", spy)
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(
            config,
            _lazy(config),
            engine_version=__version__,
            fidelity_report=True,
            out_of_core_budget_bytes=_WITHIN,
            tuning=RunTuning(resident_fallback=True, probe_routing=False),
        )
    assert refused.value.code == _OVER
    [(case, why)] = cases
    assert (case.route, case.budget_bytes, why) == (
        "floor",
        _WITHIN,
        reasons.route.FIDELITY_REPORT_REQUESTED,
    )
    assert refused.value.message == reasons.get("runtime", _OVER).summary


def _measure_over(monkeypatch: pytest.MonkeyPatch, peak: int) -> None:
    def probe(*_a: Any, **_k: Any) -> ProbeResult:
        return ProbeResult(
            conclusive=True,
            reason="measured",
            estimated_peak_bytes=peak,
            slope_bytes_per_row=1.0,
            intercept_bytes=0.0,
            low_point=ProbePoint(rows=1, peak_bytes=1),
            high_point=ProbePoint(rows=2, peak_bytes=2),
        )

    monkeypatch.setattr("decoy_engine.execution._probe.probe_peak_bytes", probe)


@pytest.mark.parametrize("entry", ["run", "physical_plan"])
def test_a_measured_peak_over_the_limit_is_held_by_both_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 2 * GIB)
    _measure_over(monkeypatch, 10 * GIB)
    kwargs: dict[str, Any] = {"fidelity_report": True, "out_of_core_budget_bytes": _BUDGET}
    # Both entries hold the job whole: only a single input over the limit refuses it.
    if entry == "run":
        result = run_pipeline(config, sources, engine_version=__version__, **kwargs)
        assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
        assert "memory_notice" in result.quality_metrics
    else:
        plan = compile_physical_plan(
            capture_physical_plan_inputs(config, sources, engine_version=__version__, **kwargs)
        )
        assert {t.driver.value for t in plan.tables} == {"full_frame"}


@pytest.mark.parametrize("always", [False, True], ids=["over_threshold", "forced"])
def test_the_notice_shows_the_price_that_led_to_it(
    monkeypatch: pytest.MonkeyPatch, always: bool
) -> None:
    _ceiling(monkeypatch, 8 * GIB)
    with _memory_notice.notice_scope():
        _memory_notice.consider(GIB)  # quiet: the raw price is under the threshold
        _memory_notice.consider(20 * GIB if not always else 2 * GIB, always=always)
        sent = _memory_notice.sent_assessment()
    assert sent is not None
    assert sent.need_bytes == (2 * GIB if always else 20 * GIB)


@pytest.mark.parametrize(("budget", "due"), [(_BUDGET, True), (32 * GIB, False)])
def test_the_plan_says_whether_the_notice_is_due(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: int, due: bool
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 64 * GIB)
    planned = explain_pipeline(
        config,
        sources,
        engine_version=__version__,
        fidelity_report=True,
        out_of_core_budget_bytes=budget,
        tuning=RunTuning(probe_routing=False),
    )
    assert planned.memory_notice_due is due


def test_a_deferred_probe_leaves_the_notice_due_and_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A job the probe would measure: no column's values are all distinct.
    config = _fk_pure_mask_config(tmp_path, n=50_000)
    sources = _fk_sources(config)
    _ceiling(monkeypatch, 64 * GIB)
    planned = explain_pipeline(
        config,
        sources,
        engine_version=__version__,
        fidelity_report=True,
        out_of_core_budget_bytes=_BUDGET,
    )
    assert (planned.probe_required, planned.memory_notice_due) == (True, True)


def test_a_run_that_says_nothing_has_no_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 64 * GIB)
    events = Events()
    run_pipeline(config, sources, engine_version=__version__, progress=events)
    assert events.notices() == []


# -- the limit decides, never the budget -------------------------------------------------------

_LIMIT = 16 * GIB
_HELD = {
    "key_cycle": (True, {}),
    "fidelity": (False, {"fidelity_report": True}),
    "output_check": (False, {"post_validation": True}),
}


def _held_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: str, entry: str, proven: int
) -> tuple[dict[str, Any], Any, dict[str, Any]]:
    """A 16 GiB machine, a routing budget far under it, and inputs that prove `proven` bytes.

    `fallback` is the read of lazy sources before routing; `routing` starts from resident tables.
    """
    cycle, checks = _HELD[job]
    config, sources = _linked(tmp_path, cycle=cycle)
    _ceiling(monkeypatch, _LIMIT)
    monkeypatch.setattr(_memory_notice, "proven_floor", lambda _sources: proven)
    if entry == "fallback":
        sources = _lazy(config)
    tuning = RunTuning(resident_fallback=entry == "fallback", probe_routing=False)
    return config, sources, {"out_of_core_budget_bytes": _BUDGET, "tuning": tuning, **checks}


@pytest.mark.parametrize("entry", ["fallback", "routing"])
@pytest.mark.parametrize("job", list(_HELD))
def test_proven_bytes_over_the_budget_and_under_the_limit_run_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: str, entry: str
) -> None:
    config, sources, kwargs = _held_job(tmp_path, monkeypatch, job, entry, 5 * GIB)
    events = Events()
    result = run_pipeline(config, sources, engine_version=__version__, progress=events, **kwargs)
    assert result.outputs["c"].num_rows == ROWS
    assert len(events.notices()) == 1


@pytest.mark.parametrize("entry", ["fallback", "routing"])
@pytest.mark.parametrize("job", list(_HELD))
def test_proven_bytes_over_the_limit_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, job: str, entry: str
) -> None:
    config, sources, kwargs = _held_job(tmp_path, monkeypatch, job, entry, _LIMIT + 1)
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(config, sources, engine_version=__version__, **kwargs)
    assert refused.value.code == _OVER


def test_a_transform_that_shrinks_the_input_leaves_the_decision_to_routing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The raw parent is over the limit; the one row the limit keeps is what routing judges.
    parent, child = fk_tables(8192)
    config = fk_config(
        tmp_path, parent, child.slice(0, 1), parent_transforms=[{"op": "limit", "n": 1}]
    )
    sources = {n: build_lazy_source(n, d) for n, d in config["sources"].items()}
    monkeypatch.setitem(_mem_estimate._K_INTERCEPT_BYTES, "full_frame", 0)
    # Only the kill ceiling and the routing budget are small: the run itself needs its memory.
    monkeypatch.setattr(_budget, "_MIN_BUDGET_BYTES", 1)
    monkeypatch.setattr(_resident_fit, "kill_ceiling", lambda: 96 * 1024)
    # The key check after the run sizes its own scan from the budget; that is not under test.
    real = _gate.resolve_ooc_memory_limit
    monkeypatch.setattr(_gate, "resolve_ooc_memory_limit", lambda _budget_bytes: real(1 << 30))
    events = Events()
    result = run_pipeline(
        config,
        sources,
        engine_version=__version__,
        progress=events,
        fidelity_report=True,
        out_of_core_budget_bytes=80 * 1024,
        tuning=RunTuning(resident_fallback=True, probe_routing=False),
    )
    assert result.outputs["parent"].num_rows == 1
    assert len(events.notices()) == 1


def test_a_job_near_the_limit_with_empty_cells_runs_as_before_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The price is advice: with or without it, the same job takes the same route and runs.
    config, sources = _linked(tmp_path, cycle=False)
    sources = {
        name: table.set_column(
            0,
            table.column_names[0],
            pa.array([None if i == 7 else v for i, v in enumerate(table.column(0).to_pylist())]),
        )
        if name == "c"
        else table
        for name, table in sources.items()
    }
    _ceiling(monkeypatch, 64 * GIB)
    unpriced_route = run_pipeline(config, sources, engine_version=__version__)
    _ceiling(monkeypatch, 40 << 20)
    events = Events()
    result = run_pipeline(config, sources, engine_version=__version__, progress=events)
    mode = result.quality_metrics["execution"]["execution_mode"]
    assert mode == unpriced_route.quality_metrics["execution"]["execution_mode"]
    assert len(events.notices()) == 1
