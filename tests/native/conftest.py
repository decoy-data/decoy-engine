"""Fixtures of the native-route tests."""

from __future__ import annotations

import pytest


@pytest.fixture
def when_type_rule_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run refuses a `when:` over a time column. These tests use one only to have a referenced
    column that pandas cannot convert, so the rule is off and the conversion is reached."""
    monkeypatch.setattr(
        "decoy_engine.expressions._when_types.literal_problem", lambda _held, _value: None
    )
