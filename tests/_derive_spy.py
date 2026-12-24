"""Spy on the `derive` calls of the composite generators.

Shared by every suite that counts derives per row or asserts that a path makes none. The generator
modules import `derive` by name, so the spy patches each binding they call through; patching only
`determinism.derive` would observe nothing. A zero-call assertion is only worth something when the
spy is known to be live, so `derive_calls` gives a positive control for the caller to run first."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from decoy_engine.generation.composite import _frames, _person

# Every composite module that calls `derive` through its own module-level name.
_BINDINGS = (_frames, _person)


def derive_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Patch every composite `derive` binding; the returned list gets one namespace per call."""
    calls: list[str] = []
    for module in _BINDINGS:
        real = module.derive

        def counting(
            seed: bytes, namespace: str, frame: bytes, _real: Callable[..., bytes] = real
        ) -> bytes:
            calls.append(namespace)
            return _real(seed, namespace, frame)

        monkeypatch.setattr(module, "derive", counting)
    return calls
