"""F31 AE1b3: ``DecoyError`` keeps an exact ``SafeText`` first argument without changing ``str``,
``args`` or the pickle form (case E1)."""

from __future__ import annotations

import pickle
from concurrent.futures import ProcessPoolExecutor

import pytest

from decoy_engine._error_base import DecoyError, safe_text_of
from decoy_engine._safe_text import WITHHELD, SafeText
from decoy_engine.safe_output import render_failure, safe_error_label

_CANARY = "DECOY_CANARY_F31_E1"


class _OwnError(DecoyError):
    def __init__(self, text: object, extra: int = 0) -> None:
        super().__init__(text)
        self.extra = extra


class _LossyError(DecoyError):
    """A class with its own ``__reduce__`` that rebuilds from its message text only."""

    def __init__(self, text: object) -> None:
        super().__init__(text)

    def __reduce__(self):  # type: ignore[no-untyped-def]
        return (type(self), (str(self),))


def _roundtrip_in_pool(exc: DecoyError) -> DecoyError:
    with ProcessPoolExecutor(max_workers=1) as pool:
        return pool.submit(pickle.loads, pickle.dumps(exc)).result()


def test_a_safe_text_first_argument_is_kept_and_str_stays_as_before() -> None:
    text = SafeText.const("x")
    exc = DecoyError(text)
    assert str(exc) == "x" and exc.args == ("x",)
    assert safe_text_of(exc) is text
    assert type(exc.args[0]) is str


def test_later_arguments_pass_on_unchanged() -> None:
    exc = DecoyError(SafeText.const("x"), 7, "y")
    assert exc.args == ("x", 7, "y")


@pytest.mark.parametrize("arg", ["plain", WITHHELD, "", None, 3])
def test_anything_else_stores_nothing(arg: object) -> None:
    exc = DecoyError(arg)
    assert safe_text_of(exc) is None
    assert exc.args == (arg,)


def test_no_arguments_store_nothing() -> None:
    exc = DecoyError()
    assert exc.args == () and safe_text_of(exc) is None


def test_a_subclass_with_its_own_init_keeps_the_text() -> None:
    exc = _OwnError(SafeText.const("own"), 2)
    assert str(exc) == "own" and str(safe_text_of(exc)) == "own" and exc.extra == 2


def test_a_planted_str_is_not_safe_text() -> None:
    exc = DecoyError("plain")
    exc.__dict__["_safe_text"] = _CANARY
    assert safe_text_of(exc) is None
    assert str(render_failure(exc)) == "DecoyError"


def test_only_an_engine_error_is_read() -> None:
    other = ValueError("v")
    other._safe_text = SafeText.const("no")  # type: ignore[attr-defined]
    assert safe_text_of(other) is None


def test_the_default_pickle_keeps_the_text_and_the_args() -> None:
    exc = DecoyError(SafeText.const("x"))
    back = pickle.loads(pickle.dumps(exc))  # noqa: S301 - bytes just produced
    assert back.args == ("x",) and str(safe_text_of(back)) == "x"


def test_a_pool_round_trip_keeps_the_text() -> None:
    back = _roundtrip_in_pool(DecoyError(SafeText.const("pooled")))
    assert str(safe_text_of(back)) == "pooled" and back.args == ("pooled",)


def test_a_custom_reduce_loses_the_text_and_renders_the_label() -> None:
    exc = _LossyError(SafeText.const("lost text"))
    assert str(render_failure(exc)) == "lost text"
    for back in (pickle.loads(pickle.dumps(exc)), _roundtrip_in_pool(exc)):  # noqa: S301
        assert type(back) is _LossyError and str(back) == "lost text"
        assert safe_text_of(back) is None
        assert str(render_failure(back)) == str(safe_error_label(back))
        assert _CANARY not in str(render_failure(back))


def test_model_pack_load_error_loses_the_text_and_renders_its_label() -> None:
    """D4 on a production class: its reducer keeps the plain message and cause only."""
    from decoy_engine.profiling.model_pack.loader import ModelPackLoadError

    exc = ModelPackLoadError(SafeText.const("pack is unreadable"))  # type: ignore[arg-type]
    assert str(safe_text_of(exc)) == "pack is unreadable"
    assert str(render_failure(exc)) == "pack is unreadable"
    for back in (pickle.loads(pickle.dumps(exc)), _roundtrip_in_pool(exc)):  # noqa: S301
        assert type(back) is ModelPackLoadError
        assert str(back) == "pack is unreadable" and back.cause == "pack"
        assert safe_text_of(back) is None
        assert str(render_failure(back)) == str(safe_error_label(back))
