"""The text of a summary-only coded refusal (`ExecutionError` and `PlanCompileError` families).

Those families print the reason registry summary of their resolved code and nothing else, so a
test pins the code and this text instead of matching prose that named a table, column or value.
"""

from __future__ import annotations

import functools
import inspect
import re
from typing import Any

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


def record_calls(monkeypatch: Any, owner: Any, name: str) -> list[dict[str, Any]]:
    """Wrap ``owner.name`` so each call appends its bound arguments (``self`` included for a
    method) to the returned list, then runs the real callable.

    A coded refusal drops its free text, so a test that must prove which table, column, chunk or
    capability a raise site named reads the arguments the site handed to the real factory or
    constructor instead of the public text.
    """
    real = getattr(owner, name)
    signature = inspect.signature(real)
    calls: list[dict[str, Any]] = []

    @functools.wraps(real)
    def spy(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        calls.append(dict(bound.arguments))
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, spy)
    return calls


def ctor_args_of(calls: list[dict[str, Any]], exc: BaseException) -> dict[str, Any]:
    """The constructor arguments recorded by `record_calls` for exactly the instance ``exc``."""
    mine = [c for c in calls if c.get("self") is exc]
    assert len(mine) == 1, len(mine)
    return mine[0]
