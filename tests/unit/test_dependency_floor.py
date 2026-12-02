"""DATE-SHIFT-TYPED S1b-2b: the engine needs pandas 2.0, the first release that holds datetime64[ms]."""

from __future__ import annotations

from importlib.metadata import requires

from packaging.requirements import Requirement
from packaging.version import Version


def test_the_pandas_floor_is_two_point_zero() -> None:
    pandas = next(r for r in map(Requirement, requires("decoy-engine") or []) if r.name == "pandas")
    lows = [Version(s.version) for s in pandas.specifier if s.operator == ">="]
    assert lows == [Version("2.0")]


def test_recovery_is_retired() -> None:
    import decoy_engine.profile.arrow as arrow

    assert not hasattr(arrow, "recover_temporal_profile")
    assert "recover_temporal_profile" not in arrow.__all__
