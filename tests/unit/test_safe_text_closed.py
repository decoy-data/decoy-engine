"""F31 AE1b2: ``SafeText.from_closed_source`` takes text only from the two closed sources.

The two real functions are in ``tests/unit/safe_output/test_closed_text.py``. Here the gate is
tested with a made-up module whose functions are put in ``CLOSED_SOURCES`` for one test, so a
refusal can be shown for an unlisted function, a nested one, a lambda, a copy in another module,
a function saved before a reload, a mint caller and a registered CLI key. Failing seeds are built
at run time so no literal can match them.
"""

from __future__ import annotations

import importlib
import logging
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import _safe_text, reasons
from decoy_engine._safe_text import WITHHELD, SafeText, _closed, _mint, register_mint_callers
from decoy_engine.safe_output import _closed_text

_MODULE = "decoy.fixture_closed"
_SRC = textwrap.dedent(
    """
    from decoy_engine._safe_text import SafeName, SafeText


    def closed(text):
        return SafeText.from_closed_source(text)


    def unlisted(text):
        return SafeText.from_closed_source(text)


    def outer(text):
        def inner():
            return SafeText.from_closed_source(text)
        return inner()


    def via_lambda(text):
        return (lambda: SafeText.from_closed_source(text))()


    def mints(name):
        return SafeName.identifier(name)
    """
)


def _canary() -> str:
    return "".join(["CANARY", "-", "5530"])


def _load(module: str = _MODULE) -> dict[str, Any]:
    namespace: dict[str, Any] = {"__name__": module}
    exec(compile(_SRC, f"<{module}>", "exec"), namespace)  # noqa: S102
    return namespace


@pytest.fixture
def closed(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    keys = frozenset(f"{_MODULE}:{k}" for k in ("closed", "outer", "via_lambda", "mints"))
    monkeypatch.setattr(_closed, "CLOSED_SOURCES", keys)
    return _load()


@pytest.fixture
def production() -> Iterator[None]:
    previous = _safe_text._set_strict(False)
    yield
    _safe_text._set_strict(previous)


@pytest.fixture(autouse=True)
def _fresh_registry() -> Iterator[None]:
    _mint._reset_mint_registry_for_tests()
    yield
    _mint._reset_mint_registry_for_tests()


# C1: an unlisted caller is refused and the text is in no log line.
def test_an_unlisted_function_is_refused_and_the_text_is_not_logged(
    closed: dict[str, Any], production: None, caplog: pytest.LogCaptureFixture
) -> None:
    canary = _canary()
    with caplog.at_level(logging.WARNING, logger="decoy_engine._safe_text"):
        assert closed["unlisted"](canary) is WITHHELD
    assert canary not in caplog.text
    assert len(caplog.records) == 1


def test_the_real_unlisted_caller_is_refused_under_strict() -> None:
    canary = _canary()
    with pytest.raises(TypeError) as err:
        SafeText.from_closed_source(canary)
    assert canary not in str(err.value)


# C2: a listed function gets its text.
def test_a_listed_function_gets_its_text(closed: dict[str, Any]) -> None:
    made = closed["closed"]("a fixed summary")
    assert type(made) is SafeText
    assert str(made) == "a fixed summary"


# C3: the key names one code object.
def test_a_nested_function_and_a_lambda_are_refused(closed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        closed["outer"]("text")
    with pytest.raises(TypeError):
        closed["via_lambda"]("text")


def test_the_same_function_in_another_module_is_refused(closed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        _load("decoy.other_fixture_closed")["closed"]("text")


def test_a_function_saved_before_a_reload_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "closed_reload_fixture.py").write_text(_SRC, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(_closed, "CLOSED_SOURCES", frozenset({"closed_reload_fixture:closed"}))
    module = importlib.import_module("closed_reload_fixture")
    try:
        saved = module.closed
        assert str(saved("text")) == "text"
        importlib.reload(module)
        with pytest.raises(TypeError):
            saved("text")
        assert str(module.closed("text")) == "text"
    finally:
        sys.modules.pop("closed_reload_fixture", None)


# C4: the two lists do not mix.
def test_a_mint_caller_cannot_call_from_closed_source(
    closed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_mint, "MINT_CALLERS", frozenset({f"{_MODULE}:unlisted"}))
    with pytest.raises(TypeError):
        closed["unlisted"]("text")


def test_a_registered_key_cannot_call_from_closed_source(
    closed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_mint, "_CLI_REGISTRAR", __name__)
    register_mint_callers({f"{_MODULE}:unlisted"})
    assert _mint.registered_keys() == {f"{_MODULE}:unlisted"}
    with pytest.raises(TypeError):
        closed["unlisted"]("text")


def test_a_closed_source_cannot_mint_a_name(closed: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        closed["mints"]("orders")


# C5: the list is exactly two functions and the mint pin is untouched.
def test_the_closed_sources_are_exactly_the_two_functions() -> None:
    assert {
        "decoy_engine.reasons._registry:safe_reason_summary",
        "decoy_engine.safe_output._closed_text:safe_error_label",
    } == _closed.CLOSED_SOURCES
    # safe_output re-exports the defining function itself, so the guard sees one source.
    assert _closed_text.safe_reason_summary is reasons.safe_reason_summary
    assert reasons.safe_reason_summary.__module__ == "decoy_engine.reasons._registry"
    assert _closed_text.safe_error_label.__name__ == "safe_error_label"
    assert frozenset() == _mint.MINT_CALLERS


class _Sub(str):
    __slots__ = ()

    def __len__(self) -> int:  # a subclass's code must not run
        raise AssertionError("subclass code ran")


# C6: the text rule.
@pytest.mark.parametrize(
    "text",
    [5, None, b"bytes", _Sub("text"), "", "a" * 513, "two\nlines", "tab\there", "nul\x00"],
    ids=["int", "none", "bytes", "subclass", "empty", "513", "newline", "tab", "nul"],
)
def test_a_text_that_breaks_the_rule_is_refused(closed: dict[str, Any], text: object) -> None:
    with pytest.raises(TypeError):
        closed["closed"](text)


@pytest.mark.parametrize("text", ["a", "a" * 512, "Café summary."], ids=["one", "max", "accent"])
def test_a_text_inside_the_rule_is_accepted(closed: dict[str, Any], text: str) -> None:
    assert str(closed["closed"](text)) == text


def test_a_refusal_in_production_is_withheld(closed: dict[str, Any], production: None) -> None:
    assert closed["closed"](5) is WITHHELD
    assert closed["closed"]("two\nlines") is WITHHELD
