"""One way for a test to steer the two routing flags, registered from `tests/conftest.py`.

`_pipeline_routing.USE_BYTE_ESTIMATE_ROUTING` and `USE_PROBE_ROUTING` are module constants that
`build_run_context` and `capture_physical_plan_inputs` read at call time, so both sides of a
shadow or equivalence test see one value. A test turns a flag off with `override_routing` (a
context manager, for code with no fixture: Hypothesis bodies, scenario functions, spawn
workers) or the `routing_overrides` fixture (the rest of the test).

In-process only. A spawned child process imports a fresh module, so it must apply its own
override.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest

from decoy_engine.execution import _pipeline_routing

# One list of targets so the context manager and the fixture patch the same two attributes.
_BYTE_ESTIMATE = "USE_BYTE_ESTIMATE_ROUTING"
_PROBE = "USE_PROBE_ROUTING"

RoutingSetter = Callable[..., None]


def _apply(patch: pytest.MonkeyPatch, *, byte_estimate: bool | None, probe: bool | None) -> None:
    for name, value in ((_BYTE_ESTIMATE, byte_estimate), (_PROBE, probe)):
        if value is not None:
            patch.setattr(_pipeline_routing, name, value)


@contextmanager
def override_routing(
    *, byte_estimate: bool | None = None, probe: bool | None = None
) -> Iterator[None]:
    """Set the named flags for the block. A flag left as `None` is not touched.

    Each flag goes back to the value it had on entry, so nested blocks unwind in order.
    """
    with pytest.MonkeyPatch.context() as patch:
        _apply(patch, byte_estimate=byte_estimate, probe=probe)
        yield


@pytest.fixture
def routing_overrides(monkeypatch: pytest.MonkeyPatch) -> RoutingSetter:
    """A setter whose values last until the test ends. Use `override_routing` for one call of a
    pair: the setter would also turn the other call off."""

    def set_routing(*, byte_estimate: bool | None = None, probe: bool | None = None) -> None:
        _apply(monkeypatch, byte_estimate=byte_estimate, probe=probe)

    return set_routing
