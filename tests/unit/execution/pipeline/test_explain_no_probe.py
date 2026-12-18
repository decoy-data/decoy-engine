"""ROA E3 round 2: `explain_pipeline` never starts the memory probe's isolated run.

The probe measures a job by running it in a child process, so a plan-only call must stop at the
shared probe boundary and say the route is unmeasured. `run_pipeline` still probes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import _probe, explain_pipeline
from decoy_engine.execution import out_of_core as ooc
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import lower_bound_bytes, resident_spec
from tests.unit.execution import _auto_chunk_support as support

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
