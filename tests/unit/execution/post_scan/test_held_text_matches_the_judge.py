"""What a run still holds of its source spellings when it seals is what the check still has to read,
which is nothing: a route that judges a table takes its text as it goes, and a route that writes
its batches to a sink keeps none. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import DeclaredCastRun
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _run

CASES = [(r, s) for r in ROUTES for s in (True, False) if not (r == "chunked" and not s)]


@pytest.mark.parametrize("fidelity", [False, True], ids=["plain", "fidelity"])
@pytest.mark.parametrize(
    "route, sink", CASES, ids=[f"{r}-{'sink' if s else 'collected'}" for r, s in CASES]
)
def test_a_finished_run_holds_no_source_spelling(
    route: str, sink: bool, fidelity: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[bool] = []
    real = DeclaredCastRun.finish

    def finish(self: DeclaredCastRun) -> Any:
        held.append(bool(getattr(self, "_texts", None)))
        return real(self)

    monkeypatch.setattr(DeclaredCastRun, "finish", finish)

    _run(tmp_path, route, sink=sink, **({"fidelity_report": True} if fidelity else {}))

    assert held == [False]
