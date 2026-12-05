"""RELEASE_PHASE is the engine-owned switch the pre-GA to GA gates read."""

from __future__ import annotations

import decoy_engine
from decoy_engine.release import RELEASE_PHASE, is_pre_ga


def test_release_phase_is_a_known_value() -> None:
    assert RELEASE_PHASE in ("pre-ga", "ga")


def test_is_pre_ga_tracks_the_constant() -> None:
    assert is_pre_ga() == (RELEASE_PHASE == "pre-ga")


def test_currently_pre_ga() -> None:
    # We are not live yet. This test is the tripwire for the GA flip: when
    # RELEASE_PHASE moves to "ga", update it deliberately alongside the gates
    # that branch on it (compat corpus, section 8.1 deletion policy).
    assert RELEASE_PHASE == "pre-ga"
    assert is_pre_ga() is True


def test_not_exported_from_the_root() -> None:
    # 24zj W5: `decoy_engine.release` is the only import path for the release switch.
    for name in ("RELEASE_PHASE", "ReleasePhase", "is_pre_ga"):
        assert name not in decoy_engine.__all__
        assert not hasattr(decoy_engine, name)
