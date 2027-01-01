"""The lowest version the engine admits of each library it computes with is one it was tested with."""

from __future__ import annotations

from importlib.metadata import requires

import pytest
from packaging.requirements import Requirement
from packaging.version import Version


@pytest.mark.parametrize(
    ("name", "floor"), [("pandas", "2.3.3"), ("polars", "1.42.0"), ("pyarrow", "24.0.0")]
)
def test_the_floor_is_a_tested_version(name: str, floor: str) -> None:
    found = next(r for r in map(Requirement, requires("decoy-engine") or []) if r.name == name)
    lows = [Version(s.version) for s in found.specifier if s.operator == ">="]
    assert lows == [Version(floor)]


def test_recovery_is_retired() -> None:
    import decoy_engine.profile.arrow as arrow

    assert not hasattr(arrow, "recover_temporal_profile")
    assert "recover_temporal_profile" not in arrow.__all__
