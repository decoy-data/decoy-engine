"""The lowest version the engine admits of each library it computes with is one it was tested with."""

from __future__ import annotations

import tomllib
from importlib.metadata import requires
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

LOCK = Path(__file__).resolve().parents[2] / "uv.lock"


def _locked(name: str) -> Version:
    packages = tomllib.loads(LOCK.read_text(encoding="utf-8"))["package"]
    [version] = [p["version"] for p in packages if p["name"] == name]
    return Version(version)


@pytest.mark.parametrize("name", ["pandas", "polars", "pyarrow", "pydantic"])
def test_the_floor_is_the_locked_version(name: str) -> None:
    found = next(r for r in map(Requirement, requires("decoy-engine") or []) if r.name == name)
    lows = [Version(s.version) for s in found.specifier if s.operator == ">="]
    assert lows == [_locked(name)]


def test_recovery_is_retired() -> None:
    import decoy_engine.profile.arrow as arrow

    assert not hasattr(arrow, "recover_temporal_profile")
    assert "recover_temporal_profile" not in arrow.__all__
