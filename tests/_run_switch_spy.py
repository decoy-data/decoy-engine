"""Spy on the switch keywords each run context is built with.

Shared by every suite that has to see which lane switches the engine received, not only which
ones the test passed."""

from __future__ import annotations

from typing import Any

import pytest


def spy_run_switches(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, bool]]:
    """One entry per run context the engine builds, holding the switch keywords it received.

    The off arms pass their switch as `tuning=`, so a helper that quietly dropped it would still
    run; this is how a test sees what the engine actually got."""
    from decoy_engine.execution import _pipeline_context

    names = (
        "chunked_dispatcher_enabled",
        "multi_table_dispatch_enabled",
        "unified_slice_enabled",
        "use_byte_estimate_routing",
        "use_probe_routing",
        "resident_fallback",
    )
    seen: list[dict[str, bool]] = []
    real = _pipeline_context.build_run_context

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append({name: kwargs[name] for name in names})
        return real(*args, **kwargs)

    monkeypatch.setattr(_pipeline_context, "build_run_context", spy)
    return seen
