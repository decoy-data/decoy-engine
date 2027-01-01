"""A run the post-scan gate blocks seals nothing, on every route, and its cast run is aborted.
All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import DeclaredCastRun
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _repadded, _run


def _watch(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    for name in ("finish", "abort"):
        real = getattr(DeclaredCastRun, name)

        def spy(self: Any, *args: Any, _real: Any = real, _name: str = name, **kw: Any) -> Any:
            calls.append(_name)
            return _real(self, *args, **kw)

        monkeypatch.setattr(DeclaredCastRun, name, spy)
    return calls


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_blocked_run_leaves_no_sealed_quarantine_and_aborts_the_cast_run(
    route: str, sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if route == "chunked" and not sink:
        pytest.skip("a stream run needs a sink")
    _repadded(monkeypatch)
    calls = _watch(monkeypatch)

    with pytest.raises(PostScanBlockedError):
        _run(tmp_path, route, sink=sink)

    assert "abort" in calls
    if not sink:  # a collected verdict comes first; a sink's comes at its commit, then the abort
        assert "finish" not in calls
    assert not list((tmp_path / "out").glob("*.parquet"))
