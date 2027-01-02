"""What a run still holds of its source spellings when it seals is what the check still has to read,
which is nothing: a route that judges a table takes its text as it goes, and a route that writes
its batches to a sink keeps none, whatever would keep a chunked lane's output resident. All values
are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import DeclaredCastRun, profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job

CASES = [(r, s) for r in ROUTES for s in (True, False) if not (r == "chunked" and not s)]


@pytest.mark.parametrize("quarantine", [False, True], ids=["plain", "quarantine-on"])
@pytest.mark.parametrize(
    "route, sink", CASES, ids=[f"{r}-{'sink' if s else 'collected'}" for r, s in CASES]
)
def test_a_finished_run_holds_no_source_spelling(
    route: str, sink: bool, quarantine: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[bool] = []
    real = DeclaredCastRun.finish

    def finish(self: DeclaredCastRun) -> Any:
        held.append(bool(getattr(self, "_texts", None)))
        return real(self)

    monkeypatch.setattr(DeclaredCastRun, "finish", finish)
    config = _job(tmp_path, route, _texts())
    if quarantine:  # a consumer that keeps a chunked lane's output resident
        config["quarantine"] = {
            "enabled": True,
            "output_path": str(tmp_path / "q.jsonl"),
            "triggers": ["format_error"],
        }
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")

    with without_companion():
        try:
            run_pipeline(config, sources, engine_version="held", **knobs)
        except Exception as refused:  # a route that cannot take the job says so, by its code
            assert getattr(refused, "code", None) is not None, type(refused).__name__
            return

    assert held == [False]
