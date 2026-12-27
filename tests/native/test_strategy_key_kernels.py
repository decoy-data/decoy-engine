"""A compiled kernel receives the key of the strategy it draws for."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.determinism import ROOT_STRATEGIES, STRATEGY_NAMES, strategy_root
from tests.acceptance.key_purposes._run import MASK_ROOT, ROUTE_KWARGS, run
from tests.acceptance.key_purposes.test_mask_root_use import JOBS
from tests.parity._companion_gate import require_companion

# Jobs whose named route draws `fpe` in the compiled kernel.
FPE_KERNEL_RUNS = [("sequential", "fpe"), ("chunked", "fpe"), ("out_of_core", "fpe")]

OWN_ROOTS = {strategy_root(MASK_ROOT, s): s for s in STRATEGY_NAMES - ROOT_STRATEGIES}


def _spy(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bytes]]:
    """Record every key-sized bytes argument that reaches a compiled entry point."""
    require_companion()
    from decoy_engine_native import _kernel

    received: list[tuple[str, bytes]] = []

    def recorded(name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            for value in (*args, *kwargs.values()):
                if isinstance(value, bytes) and (value == MASK_ROOT or value in OWN_ROOTS):
                    received.append((name, value))
            return real(*args, **kwargs)

        return call

    for name in dir(_kernel):
        real = getattr(_kernel, name)
        if not name.startswith("_") and callable(real):
            monkeypatch.setattr(_kernel, name, recorded(name, real))
    return received


@pytest.mark.parametrize(
    ("route", "name"), [(route, name) for name, case in JOBS.items() for route in case.routes]
)
def test_a_kernel_receives_no_other_strategys_key(
    route: str, name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    received = _spy(monkeypatch)
    case = JOBS[name]
    run(tmp_path, case.tables, **ROUTE_KWARGS[route], **case.kwargs())
    labels = set(case.labels)
    allowed = {strategy_root(MASK_ROOT, s) for s in labels} | (
        {MASK_ROOT} if labels & ROOT_STRATEGIES else set()
    )
    assert {key for _, key in received} <= allowed


@pytest.mark.parametrize(("route", "name"), FPE_KERNEL_RUNS)
def test_the_fpe_kernel_receives_the_fpe_root(
    route: str, name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    received = _spy(monkeypatch)
    case = JOBS[name]
    run(tmp_path, case.tables, **ROUTE_KWARGS[route], **case.kwargs())
    assert set(received) == {("fpe_transform_batch", strategy_root(MASK_ROOT, "fpe"))}
