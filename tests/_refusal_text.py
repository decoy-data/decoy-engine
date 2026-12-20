"""The text of a summary-only coded refusal (`ExecutionError` and `PlanCompileError` families).

Those families print the reason registry summary of their resolved code and nothing else, so a
test pins the code and this text instead of matching prose that named a table, column or value.
"""

from __future__ import annotations

import importlib
import re
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.reasons import ReasonCode


def summary_text(code: ReasonCode) -> str:
    """The text a coded refusal carries for the registered ``code``."""
    return reasons.get(code.namespace, str.__str__(code)).summary


def assert_summary_only(exc: BaseException, code: ReasonCode | str) -> None:
    """``exc`` carries ``code`` (in its namespace when ``code`` is a ``ReasonCode``) and exactly
    the summary of its resolved code as text."""
    got = getattr(exc, "code", None)
    assert got == code, (got, code)
    assert isinstance(got, ReasonCode), type(got)
    if isinstance(code, ReasonCode):
        assert got.namespace == code.namespace, (got.namespace, code.namespace)
    assert str(exc) == summary_text(got), str(exc)
    # `.message` is read apart from `str(exc)`, so a leak through it alone must fail here too.
    if hasattr(exc, "message"):
        assert exc.message == str(exc), exc.message


def assert_summary_text(exc: BaseException) -> None:
    """The text of ``exc`` (and its ``.message``) is exactly the summary of its resolved code."""
    code = getattr(exc, "code", None)
    assert isinstance(code, ReasonCode), (type(code), code)
    assert str(exc) == summary_text(code), str(exc)
    assert getattr(exc, "message", str(exc)) == str(exc)


def summary_match(code: ReasonCode) -> str:
    """A ``pytest.raises(match=...)`` pattern for exactly the summary of ``code``."""
    return f"^{re.escape(summary_text(code))}$"


_ORPHAN_ERROR_MODULES = (
    "decoy_engine.execution._fk_resolve",
    "decoy_engine.execution._mixed_fk_bridge",
    "decoy_engine.execution.out_of_core._rewrite_pass",
    "decoy_engine.execution.out_of_core._join",
    "decoy_engine.execution.out_of_core._stream_driver",
    "decoy_engine.execution.out_of_core._batch_join",
)


def record_orphan_errors(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, int]]:
    """The ``(edge, orphan_count)`` arguments of every FAIL-policy orphan refusal, in call order.

    The refusal text is the registry summary, so it names neither the count nor the edge. The
    real builder `orphan_fk_violation_error` is wrapped in every module that binds it, so each
    route reports what it counted and which edge it chose."""
    calls: list[tuple[Any, int]] = []
    real = importlib.import_module(_ORPHAN_ERROR_MODULES[0]).orphan_fk_violation_error

    def spy(edge: Any, orphan_count: int) -> Any:
        calls.append((edge, int(orphan_count)))
        return real(edge, orphan_count)

    for name in _ORPHAN_ERROR_MODULES:
        monkeypatch.setattr(importlib.import_module(name), "orphan_fk_violation_error", spy)
    return calls
