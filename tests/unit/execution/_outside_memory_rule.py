"""For tests of the refusal itself: treat the job as one the memory rule does not cover, as a
loader job is."""

from __future__ import annotations

import pytest

from decoy_engine.execution import _pipeline_routing


def refuse_as_outside_the_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_pipeline_routing, "admits_unconfirmed", lambda *a, **k: False)
