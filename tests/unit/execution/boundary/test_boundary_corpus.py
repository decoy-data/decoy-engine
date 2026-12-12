"""C0 acceptance: the new boundary scenarios are recorded and each shows its witness.

Plan: docs/plans/2026-12-10-routing-1x.md 4.2, 4.5 and 4.7. Regenerate the record only on a
Linux node in the `uv.lock` environment, and only in a tests-only change:
`R3_WRITE_BASELINES=1 pytest tests/unit/execution/boundary/test_boundary_corpus.py`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from decoy_engine.execution.pipeline import route_summary
from tests.unit.execution import _r3_scenarios as r3
from tests.unit.execution.boundary import _scenarios as sc
from tests.unit.execution.boundary._compare import assert_same_result

pytestmark = pytest.mark.filterwarnings("ignore")

_DIR = Path(__file__).parent
_SUCCESS = _DIR / "boundary_success_baseline.json"
_FAILURE = _DIR / "boundary_failure_baseline.json"


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


@pytest.mark.skipif(not os.environ.get("R3_WRITE_BASELINES"), reason="baseline writer")
def test_write_baseline(tmp_path: Path) -> None:
    for path, scenarios, snap in (
        (_SUCCESS, sc.BOUNDARY_SUCCESS, sc.success_snapshot),
        (_FAILURE, sc.BOUNDARY_FAILURE, sc.failure_snapshot),
    ):
        if not scenarios:
            continue
        out: dict[str, Any] = {}
        for name in sorted(scenarios):
            scratch = tmp_path / name
            scratch.mkdir()
            out[name] = snap(name, scratch)
        path.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")


@pytest.mark.parametrize("name", sorted(sc.BOUNDARY_SUCCESS))
def test_scenario_is_unchanged(name: str, tmp_path: Path) -> None:
    baseline = _load(_SUCCESS)
    assert name in baseline, "record missing; write it on main in a tests-only change"
    got = sc.success_snapshot(name, tmp_path)
    assert_same_result(got, baseline[name])


def test_the_saved_success_names_are_the_registered_names() -> None:
    """A scenario dropped from the registry must not leave a green record behind."""
    assert set(_load(_SUCCESS)) == set(sc.BOUNDARY_SUCCESS)


def test_failure_trace_is_unchanged(tmp_path: Path) -> None:
    baseline = _load(_FAILURE)
    assert set(baseline) == set(sc.BOUNDARY_FAILURE)
    for name in sorted(sc.BOUNDARY_FAILURE):
        scratch = tmp_path / name
        scratch.mkdir()
        assert_same_result(sc.failure_snapshot(name, scratch), baseline[name])


def test_every_scenario_declares_its_witness() -> None:
    assert set(sc.WITNESSES) == set(sc.BOUNDARY_SUCCESS)
    assert set(sc.BOUNDARY_FAILURE).issubset(sc.STAGE_WITNESSES)


@pytest.mark.parametrize("name", sorted(sc.BOUNDARY_SUCCESS))
def test_a_scenario_takes_the_path_it_declares(name: str, tmp_path: Path) -> None:
    """A record of the wrong route would pass its own comparison after a routing regression."""
    witness = sc.WITNESSES[name]
    got = sc.success_snapshot(name, tmp_path)
    assert got["execution"]["execution_mode"] == witness.mode
    if witness.marker is not None:
        key, present = witness.marker
        assert (key in got["quality_metrics"]) is present, f"{name}: marker {key!r}"
    if witness.route_reason is not None:
        assert got["execution"]["route_reason"] == witness.route_reason


@pytest.mark.parametrize("name", sorted(sc.BOUNDARY_SUCCESS))
def test_a_scenario_reports_the_backends_it_declares(name: str, tmp_path: Path) -> None:
    """`route_summary` is what the CLI reads: the backends that ran and whether a kernel did."""
    witness = sc.WITNESSES[name]
    summary = route_summary(sc.run_scenario(name, tmp_path).result.quality_metrics)
    assert summary.executed_backends == witness.executed_backends
    assert summary.compiled_kernel_ran is witness.compiled_kernel_ran


def _failure_scenario(name: str) -> Any:
    return sc.BOUNDARY_FAILURE.get(name) or r3.FAILURE_SCENARIOS[name]


@pytest.mark.parametrize("name", sorted(sc.STAGE_WITNESSES))
def test_a_failing_scenario_has_a_stage_witness_and_a_twin(name: str, tmp_path: Path) -> None:
    witness = sc.STAGE_WITNESSES[name]
    routes: list[str] = []
    from decoy_engine.execution import _pipeline_route_dispatch as dispatch

    real = dispatch.execute_route

    def spy(ctx: Any, decision: Any, refusals: Any) -> Any:
        routes.append(decision.route)
        return real(ctx, decision, refusals)

    with (
        mock.patch.object(dispatch, "execute_route", spy),
        r3.without_companion(),
    ):
        trace = _failure_scenario(name)(tmp_path)
    assert trace["exception"] is not None, "a failing scenario must raise"
    if witness.route is None:
        assert routes == [], "a refusal before routing never reaches execute_route"
        assert witness.twin is None
        return
    assert routes == [witness.route]
    assert witness.twin is not None
    assert witness.twin in sc.BOUNDARY_SUCCESS, "the twin is a recorded success scenario"
    assert sc.WITNESSES[witness.twin].mode == witness.route


@pytest.mark.parametrize("name", sorted(sc.STREAM_SCENARIOS))
def test_a_stream_scenario_records_its_sink_tables(name: str, tmp_path: Path) -> None:
    """A streamed split returns no `outputs`: the masked rows are only in the committed sink."""
    got = sc.success_snapshot(name, tmp_path)
    assert got["tables"] == {}
    assert got["sink_tables"], "no committed table was read back"
    assert all(t["rows"] and any(t["rows"].values()) for t in got["sink_tables"].values())


def test_the_row_error_twin_is_the_same_job_with_row_seven_repaired(tmp_path: Path) -> None:
    cfg_fail, fail = r3.bad_date_table(tmp_path, quarantine=None)
    cfg_ok, ok = r3.bad_date_table(tmp_path, quarantine=None, repaired=True)
    assert cfg_fail == cfg_ok
    assert fail.schema == ok.schema
    differing = [
        (name, i)
        for name in fail.column_names
        for i, (a, b) in enumerate(zip(fail[name].to_pylist(), ok[name].to_pylist(), strict=True))
        if a != b
    ]
    assert differing == [("d", 7)]


def test_the_live_corpus_comparison_is_type_aware(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An integer `0` where the record has `false` must fail the live comparison."""
    name = "ff_row_error_repaired"
    mutated = json.loads(json.dumps(_load(_SUCCESS)[name]))
    assert mutated["execution"]["outputs_streamed"] is False
    mutated["execution"]["outputs_streamed"] = 0
    monkeypatch.setattr(sc, "success_snapshot", lambda _name, _tmp: mutated)
    with pytest.raises(AssertionError, match="outputs_streamed"):
        test_scenario_is_unchanged(name, tmp_path)
