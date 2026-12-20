"""The text of a summary-only coded refusal (`ExecutionError` and `PlanCompileError` families).

Those families print the reason registry summary of their resolved code and nothing else, so a
test pins the code and this text instead of matching prose that named a table, column or value.
"""

from __future__ import annotations

import dataclasses
import functools
import importlib
import inspect
import re
from typing import Any

import pytest

from decoy_engine import ExecutionError, PlanCompileError, reasons
from decoy_engine.reasons import ReasonCode

_CODED_FAMILIES = (ExecutionError, PlanCompileError)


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
    assert_summary_text(exc)


def assert_summary_text(exc: BaseException) -> None:
    """The text of ``exc`` (and its ``.message``, read apart from ``str``) is exactly the summary
    of its resolved code."""
    code = getattr(exc, "code", None)
    assert isinstance(code, ReasonCode), (type(code), code)
    assert str(exc) == summary_text(code), str(exc)
    if isinstance(exc, _CODED_FAMILIES):
        # A direct read: a family member that lost `.message` must fail here, not compare `str`
        # with itself.
        assert exc.message == str(exc), exc.message
    else:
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


def _install_spy(monkeypatch: Any, owner: Any, name: str, record: Any) -> None:
    """Replace ``owner.name`` with a wrapper that binds each call's arguments (``self`` included
    for a method) and hands them, with the real callable's call thunk, to ``record``."""
    real = getattr(owner, name)
    signature = inspect.signature(real)

    @functools.wraps(real)
    def spy(*args: Any, **kwargs: Any) -> Any:
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        return record(dict(bound.arguments), lambda: real(*args, **kwargs))

    monkeypatch.setattr(owner, name, spy)


def _only(matches: list[Any]) -> Any:
    assert len(matches) == 1, len(matches)
    return matches[0]


def record_calls(monkeypatch: Any, owner: Any, name: str) -> list[dict[str, Any]]:
    """Wrap ``owner.name`` so each call appends its bound arguments to the returned list, then
    runs the real callable.

    A coded refusal drops its free text, so a test that must prove which table, column, chunk or
    capability a raise site named reads the arguments the site handed to the real factory or
    constructor instead of the public text.
    """
    calls: list[dict[str, Any]] = []

    def record(arguments: dict[str, Any], call: Any) -> Any:
        calls.append(arguments)
        return call()

    _install_spy(monkeypatch, owner, name, record)
    return calls


def ctor_args_of(calls: list[dict[str, Any]], exc: BaseException) -> dict[str, Any]:
    """The constructor arguments recorded by `record_calls` for exactly the instance ``exc``."""
    return _only([c for c in calls if c.get("self") is exc])


@dataclasses.dataclass(frozen=True)
class Outcome:
    """One call seen by `record_outcomes`: its bound arguments and the exception it ended with.

    ``exc`` is the exception the call raised, or the exception a factory returned, else ``None``.
    """

    args: dict[str, Any]
    exc: BaseException | None


def record_outcomes(monkeypatch: Any, owner: Any, name: str) -> list[Outcome]:
    """Wrap ``owner.name`` so each call appends an `Outcome`, then returns or raises as the real
    callable does.

    `record_calls` appends on entry, so the last entry may belong to another refusal. Use this
    for a raising helper or an exception factory, then read the arguments with `args_of_outcome`,
    which requires the exception the test caught.
    """
    seen: list[Outcome] = []

    def record(arguments: dict[str, Any], call: Any) -> Any:
        try:
            result = call()
        except BaseException as raised:
            seen.append(Outcome(arguments, raised))
            raise
        seen.append(Outcome(arguments, result if isinstance(result, BaseException) else None))
        return result

    _install_spy(monkeypatch, owner, name, record)
    return seen


def args_of_outcome(outcomes: list[Outcome], exc: BaseException) -> dict[str, Any]:
    """The arguments of the one recorded call whose raised or returned exception is ``exc``.

    Zero matches (the caught exception came from elsewhere), a replacement of the same code, and
    two matches all fail."""
    return _only([o for o in outcomes if o.exc is exc]).args
