"""F31 AE1b3: ``render_failure`` prints a registry summary, a stored ``SafeText`` or a label.

Each case asserts the exact text and the exact ``SafeText`` type before it asserts a canary is
absent, so a path that never ran cannot pass as "no leak".
"""

from __future__ import annotations

import logging
import pickle

import pytest

from decoy_engine import _safe_text, reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.errors import ConfigRuleError, DecoyError
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.reason_adapter import (
    ReasonContext,
    _lookup_captured,
    capture_failure,
    failure_scope,
    reason_from_exception,
)
from decoy_engine.safe_output import _render, render_failure, safe_error_label, safe_reason_summary

_CANARY = "DECOY_CANARY_F31_7Q4Z"
_SSN = "123-45-6789"
_CODE = reasons.runtime.UNIQUENESS_IMPOSSIBLE
_SUMMARY = reasons.get("runtime", str(_CODE)).summary


def _coded() -> GenerationError:
    return GenerationError(code=_CODE, message=f"table {_CANARY}")


class _UncodedError(DecoyError):
    """An engine error no reason covers."""


class _LyingError(DecoyError):
    def __str__(self) -> str:
        return _CANARY

    def __repr__(self) -> str:
        return _CANARY


class _RaisingStrError(Exception):
    def __str__(self) -> str:
        raise RuntimeError(_CANARY)


def _exact(text: object) -> str:
    assert type(text) is SafeText
    return str(text)


@pytest.fixture(params=["strict", "production"])
def mode(request: pytest.FixtureRequest):
    previous = _safe_text._set_strict(request.param == "strict")
    yield request.param
    _safe_text._set_strict(previous)


# F1
def test_a_coded_error_gives_its_catalog_summary(mode: str) -> None:
    assert _exact(render_failure(_coded())) == _SUMMARY


def test_the_summary_follows_the_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    patched = dict(reasons._registry.catalog_snapshot())
    patched[("runtime", str(_CODE))] = "A patched summary."
    monkeypatch.setattr(reasons._registry, "_SNAPSHOT", patched)
    assert _exact(render_failure(_coded())) == "A patched summary."


def test_a_decoded_ref_is_never_printed(mode: str) -> None:
    exc = _coded()
    ctx = ReasonContext.from_payload({"object_ref": _SSN, "storage_ref": _SSN})
    capture_failure(exc, context=ctx)
    assert ctx.object_ref == _SSN
    assert _exact(render_failure(exc)) == _SUMMARY


# F2, A24
def test_an_uncoded_engine_error_gives_its_stored_text(mode: str) -> None:
    assert _exact(render_failure(_UncodedError(SafeText.const("fixed words")))) == "fixed words"


def test_an_uncoded_engine_error_with_plain_text_gives_the_label(mode: str) -> None:
    assert _exact(render_failure(_UncodedError(_CANARY))) == "Exception"


def test_str_and_repr_are_never_read(mode: str) -> None:
    exc = _LyingError(SafeText.const("stored only"))
    assert _exact(render_failure(exc)) == "stored only"


# F3
def test_the_coded_summary_wins_over_stored_text(mode: str) -> None:
    exc = _coded()
    exc._safe_text = SafeText.const(_CANARY)  # type: ignore[attr-defined]
    assert _exact(render_failure(exc)) == _SUMMARY


# F4
def test_a_coded_cause_is_named_after_the_label(mode: str) -> None:
    try:
        try:
            raise _coded()
        except GenerationError as inner:
            raise ValueError(f"wrapped {_SSN}") from inner
    except ValueError as outer:
        assert _exact(render_failure(outer)) == f"ValueError caused by: {_SUMMARY}"


def test_a_cause_cycle_gives_the_label(mode: str) -> None:
    a, b = ValueError(_CANARY), ValueError(_CANARY)
    a.__cause__, b.__cause__ = b, a
    assert _exact(render_failure(a)) == "ValueError"


def test_a_chain_deeper_than_eight_gives_the_label(mode: str) -> None:
    head = ValueError(_CANARY)
    tail = head
    for _ in range(10):
        nxt = ValueError(_CANARY)
        tail.__cause__ = nxt
        tail = nxt
    tail.__cause__ = _coded()
    assert _exact(render_failure(head)) == "ValueError"


# F5
def test_plain_exception_text_is_dropped(mode: str) -> None:
    assert _exact(render_failure(ValueError(f"bad {_SSN}"))) == "ValueError"


def test_third_party_text_is_dropped(mode: str) -> None:
    import pyarrow as pa

    assert _exact(render_failure(pa.ArrowInvalid(_CANARY))) == "ArrowInvalid"


# F6
def test_a_raising_str_gives_the_label(mode: str) -> None:
    assert _exact(render_failure(_RaisingStrError())) == "Exception"


def test_a_failing_helper_gives_the_label(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(exc: BaseException) -> SafeText:
        raise RuntimeError(_CANARY)

    monkeypatch.setattr(_render, "_HELPERS", (boom,))
    assert _exact(render_failure(ValueError(_CANARY))) == "ValueError"


def test_a_failing_label_gives_the_fixed_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(exc: BaseException) -> SafeText:
        raise RuntimeError(_CANARY)

    monkeypatch.setattr(_render, "_HELPERS", (boom,))
    monkeypatch.setattr(_render, "_render_label", boom)
    assert _exact(render_failure(ValueError(_CANARY))) == "Operation failed."


# F7
def test_rendering_inside_a_scope_changes_nothing() -> None:
    exc = _coded()
    with failure_scope() as scope:
        assert scope.first is None and _lookup_captured(exc) is None
        render_failure(exc)
        render_failure(exc)
        assert scope.first is None and not scope.secondary
        assert _lookup_captured(exc) is None


def test_rendering_does_not_replace_the_first_failure() -> None:
    with failure_scope() as scope:
        first = capture_failure(ValueError("first"))
        render_failure(_coded())
        assert scope.first is first and not scope.secondary


# F8
def test_an_unexpected_error_reason_is_not_printed(mode: str) -> None:
    exc = ValueError(_CANARY)
    record = reason_from_exception(exc)
    assert (record.namespace, record.code) in _render._GENERIC_REASONS
    text = _exact(render_failure(exc))
    assert text == "ValueError" and record.summary not in text


# F10
def test_a_class_outside_the_closed_set_renders_as_exception(mode: str) -> None:
    class CliLikeError(Exception):
        def __init__(self) -> None:
            super().__init__(_CANARY)
            self._safe_text = SafeText.const("stored")

    assert _exact(render_failure(CliLikeError())) == "Exception"


# F9 and H: one sweep, both modes
def _seeds() -> list[BaseException]:
    return [
        _coded(),
        _UncodedError(SafeText.const("fixed words")),
        _UncodedError(_CANARY),
        _LyingError(_CANARY),
        ValueError(f"bad {_SSN} {_CANARY}"),
        _RaisingStrError(),
        OSError(_CANARY),
        KeyError(_CANARY),
        ConfigRuleError(f"{_CANARY}"),
        reasons.UnknownReasonError(SafeText.const("unknown reason")),
    ]


def test_the_sweep_is_exact_safe_text_with_no_canary(
    mode: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    for exc in _seeds():
        text = _exact(render_failure(exc))
        assert _CANARY not in text and _SSN not in text, type(exc).__name__
    assert _CANARY not in caplog.text and _SSN not in caplog.text


def test_the_facade_parts_agree() -> None:
    assert render_failure(ValueError(_CANARY)) == safe_error_label(ValueError(_CANARY))
    assert render_failure(_coded()) == safe_reason_summary("runtime", str(_CODE))


# A4
def test_get_reason_does_not_echo_its_arguments(mode: str) -> None:
    secret = f"postgresql://u:{_CANARY}@h/db"
    with pytest.raises(reasons.UnknownReasonError) as caught:
        reasons.get_reason(secret, "x")
    exc = caught.value
    assert str(exc) == "unknown reason" and exc.args == ("unknown reason",)
    assert exc.__cause__ is None and exc.__context__ is None
    assert _exact(render_failure(exc)) == "unknown reason"
    assert _CANARY not in repr(exc)


def test_unknown_reason_error_pickles_with_its_text() -> None:
    with pytest.raises(reasons.UnknownReasonError) as caught:
        reasons.get_reason("a", "b")
    back = pickle.loads(pickle.dumps(caught.value))  # noqa: S301 - bytes just produced
    assert str(back) == "unknown reason"
