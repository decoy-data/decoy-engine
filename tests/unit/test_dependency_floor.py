"""The temporal recovery that the pandas floor made needless stays retired."""

from __future__ import annotations


def test_recovery_is_retired() -> None:
    import decoy_engine.profile.arrow as arrow

    assert not hasattr(arrow, "recover_temporal_profile")
    assert "recover_temporal_profile" not in arrow.__all__
