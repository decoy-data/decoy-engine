"""A run the post-scan gate blocks seals nothing, on every route, and its cast run is aborted.
All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.declared_casting import DeclaredCastRun, profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.acceptance.test_f06_route_parity import _runtime
from tests.unit.execution.post_scan import test_gate_identity_rows as identity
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
    assert "finish" not in calls  # the verdict comes first on every route, sink or not
    assert not list((tmp_path / "out").glob("*.parquet"))


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_blocked_run_with_a_quarantined_row_seals_nothing(
    sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows set aside at parse and at render, then a mask that does not fire: no seal call."""
    config = identity._job(tmp_path, "resident")
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs: dict[str, Any] = dict(identity.WAYS["resident"])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")
    identity._unhashed(monkeypatch)
    calls = _watch(monkeypatch)

    with pytest.raises(PostScanBlockedError):
        run_pipeline(
            config,
            sources,
            engine_version="seal",
            quarantine_runtime=_runtime(tmp_path / "protected"),
            **knobs,
        )

    assert "abort" in calls and "finish" not in calls
    assert not list((tmp_path / "out").glob("*.parquet"))
