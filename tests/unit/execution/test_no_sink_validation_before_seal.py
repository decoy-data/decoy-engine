"""EXPECT-OFF-ROUTE S3 round 1: a no-sink bounded run judges its validators before it seals or publishes.

With no sink there is no commit to hang the verdict on, so the sequential and out-of-core routes
close the validation session themselves, ahead of the declared-casting seal and the legacy
quarantine JSONL. A failing check then leaves no artifact: the cast quarantine is aborted by the
route dispatcher (it was never sealed) and no JSONL reaches the configured path. The control runs
prove the same job does publish both when the validator passes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import _boundary
from decoy_engine.errors import ValidatorFailedError
from tests.acceptance import _f06_cells as cells
from tests.acceptance._f06_support import run

PASSING = [{"name": "regex_match", "columns": {"child": ["id"]}, "params": {"pattern": ".+"}}]
FAILING = [{"name": "regex_match", "columns": {"child": ["id"]}, "params": {"pattern": "^$"}}]


def _job(tmp_path: Path, mode: str, validators: list[dict[str, Any]], policy: str) -> Any:
    from tests.acceptance.test_f06_route_parity import _runtime

    corpus = cells.build_corpus("date/iso8601/v1|parse", invalid=True)
    cfg, sources = cells._relational(tmp_path, corpus, policy)
    qpath = tmp_path / "legacy-quarantine.jsonl"
    cfg["validators"] = validators
    cfg["quarantine"] = {"enabled": True, "output_path": str(qpath), "triggers": ["format_error"]}
    runtime = _runtime(tmp_path / "cast-q")
    return cfg, sources, runtime, qpath


def _artifacts(tmp_path: Path) -> list[Path]:
    root = tmp_path / "cast-q"
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


def test_sequential_failing_validator_publishes_no_quarantine_artifact(tmp_path: Path) -> None:
    cfg, sources, runtime, qpath = _job(tmp_path, "sequential", FAILING, "quarantine")
    with pytest.raises(ValidatorFailedError):
        run(cfg, sources, execution_mode="sequential", quarantine_runtime=runtime)
    assert not qpath.exists(), "the legacy quarantine JSONL must not be written"
    assert _artifacts(tmp_path) == [], "the sealed declared-casting quarantine must be discarded"


def test_sequential_control_publishes_both_artifacts_when_the_validator_passes(
    tmp_path: Path,
) -> None:
    cfg, sources, runtime, qpath = _job(tmp_path, "sequential", PASSING, "quarantine")
    run(cfg, sources, execution_mode="sequential", quarantine_runtime=runtime)
    assert _artifacts(tmp_path), "the control must seal the declared-casting quarantine"


def test_out_of_core_failing_validator_never_seals_the_cast_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources, runtime, _ = _job(tmp_path, "out_of_core", FAILING, "null")
    sealed: list[int] = []
    real = _boundary.DeclaredCastRun.finish

    def finish(self: Any) -> Any:
        sealed.append(1)
        return real(self)

    monkeypatch.setattr(_boundary.DeclaredCastRun, "finish", finish)
    with pytest.raises(ValidatorFailedError):
        run(cfg, sources, execution_mode="out_of_core", quarantine_runtime=runtime)
    assert sealed == [], "the cast quarantine was sealed before validation judged the run"
    assert _artifacts(tmp_path) == []


def test_out_of_core_control_seals_the_cast_run_when_the_validator_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources, runtime, _ = _job(tmp_path, "out_of_core", PASSING, "null")
    sealed: list[int] = []
    real = _boundary.DeclaredCastRun.finish

    def finish(self: Any) -> Any:
        sealed.append(1)
        return real(self)

    monkeypatch.setattr(_boundary.DeclaredCastRun, "finish", finish)
    run(cfg, sources, execution_mode="out_of_core", quarantine_runtime=runtime)
    assert sealed == [1]
