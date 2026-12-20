"""The text of a summary-only coded refusal (`ExecutionError` and `PlanCompileError` families).

Those families print the reason registry summary of their resolved code and nothing else, so a
test pins the code and this text instead of matching prose that named a table, column or value.
"""

from __future__ import annotations

import re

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


def assert_summary_text(exc: BaseException) -> None:
    """The text of ``exc`` (and its ``.message``) is exactly the summary of its resolved code."""
    code = getattr(exc, "code", None)
    assert isinstance(code, ReasonCode), (type(code), code)
    assert str(exc) == summary_text(code), str(exc)
    assert getattr(exc, "message", str(exc)) == str(exc)


def summary_match(code: ReasonCode) -> str:
    """A ``pytest.raises(match=...)`` pattern for exactly the summary of ``code``."""
    return f"^{re.escape(summary_text(code))}$"
