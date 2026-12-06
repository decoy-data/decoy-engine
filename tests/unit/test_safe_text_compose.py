"""F31 AE1b1: a template composes safe parts, a count mints from a listed function, text clips.

``texts`` takes an exact ``SafeText`` and ``counts`` an exact ``SafeCount``. ``SafeCount`` uses the
same listed-caller gate as ``SafeName``; ``SafeText.clipped`` needs no gate because clipped safe
text is still safe text. Failing seeds are built at run time so no literal can match them.
"""

from __future__ import annotations

import logging
import pickle
import textwrap
from collections.abc import Iterator
from typing import Any

import pytest

from decoy_engine import _safe_text
from decoy_engine._safe_text import WITHHELD, SafeCount, SafeName, SafeText, _mint

# A made-up module the mint gate accepts; it is not an engine import path, so not `decoy_engine`.
_MODULE = "decoy.fixture_compose"
_SRC = textwrap.dedent(
    """
    from decoy_engine._safe_text import SafeCount, SafeName, SafeText


    def counted(n):
        return SafeCount.item_count(n)


    def uncounted(n):
        return SafeCount.item_count(n)


    def named(name):
        return SafeName.identifier(name)


    def joined(parts, counts):
        return SafeText.literal_template("{a} has {n}", texts=parts, counts=counts)
    """
)


def _canary() -> str:
    return "".join(["CANARY", "-", "9921"])


@pytest.fixture
def fixture() -> Iterator[dict[str, Any]]:
    # Local import of monkeypatch via the request-free route: set and restore by hand.
    original = _mint.MINT_CALLERS
    _mint.MINT_CALLERS = frozenset({f"{_MODULE}:counted", f"{_MODULE}:named"})
    namespace: dict[str, Any] = {"__name__": _MODULE}
    exec(compile(_SRC, f"<{_MODULE}>", "exec"), namespace)  # noqa: S102
    try:
        yield namespace
    finally:
        _mint.MINT_CALLERS = original


@pytest.fixture
def production() -> Iterator[None]:
    previous = _safe_text._set_strict(False)
    yield
    _safe_text._set_strict(previous)


def _text(fmt_text: str) -> SafeText:
    made = SafeText.const(fmt_text)  # type: ignore[arg-type]
    assert isinstance(made, SafeText)
    return made


# T1: a texts slot takes an exact SafeText and nothing else.
def test_a_texts_slot_prints_an_exact_safe_text() -> None:
    made = SafeText.literal_template("{a}, {b}", texts={"a": _text("one"), "b": _text("two")})
    assert str(made) == "one, two"
    assert type(made) is SafeText


def test_a_texts_slot_folds_into_a_join() -> None:
    acc = _text("a")
    for item in (_text("b"), _text("c")):
        acc = SafeText.literal_template("{a}, {b}", texts={"a": acc, "b": item})  # type: ignore[assignment]
    assert str(acc) == "a, b, c"


@pytest.mark.parametrize("kind", ["plain", "name", "withheld"])
def test_a_texts_slot_withholds_anything_but_a_safe_text(
    fixture: dict[str, Any], production: None, kind: str
) -> None:
    value = {"plain": "text", "name": fixture["named"]("orders"), "withheld": WITHHELD}[kind]
    assert str(SafeText.literal_template("at {a}", texts={"a": value})) == "at <withheld>"


class _SubText(SafeText):
    """A SafeText subclass: the only kind of value that tells `type is` apart from isinstance."""

    __slots__ = ()


def _sub(text: str) -> SafeText:
    made = _SubText.const(text)  # type: ignore[arg-type]
    assert type(made) is _SubText
    return made


def test_a_texts_slot_withholds_a_safe_text_subclass(production: None) -> None:
    made = SafeText.literal_template("at {a}", texts={"a": _sub("x")})
    assert str(made) == "at <withheld>"


def test_a_texts_slot_raises_under_strict_for_a_safe_text_subclass() -> None:
    with pytest.raises(TypeError):
        SafeText.literal_template("at {a}", texts={"a": _sub("x")})


class _Shifting(dict):  # type: ignore[type-arg]
    """Returns the safe value on the first lookup and the canary on every later one."""

    def __init__(self, first: object) -> None:
        super().__init__(a=first)
        self._reads = 0

    def __getitem__(self, key: str) -> object:
        self._reads += 1
        return super().__getitem__(key) if self._reads == 1 else _canary()


def test_a_texts_slot_reads_its_value_once() -> None:
    made = SafeText.literal_template("{a}", texts=_Shifting(_text("safe")))
    assert str(made) == "safe"


def test_clipping_a_subclass_keeps_the_subclass() -> None:
    assert type(_sub("abcdef").clipped(3)) is _SubText


def test_a_texts_slot_raises_under_strict_for_a_plain_str() -> None:
    with pytest.raises(TypeError):
        SafeText.literal_template("at {a}", texts={"a": _canary()})


def test_a_refused_texts_value_never_reaches_the_log(
    production: None, caplog: pytest.LogCaptureFixture
) -> None:
    canary = _canary()
    with caplog.at_level(logging.WARNING, logger="decoy_engine._safe_text"):
        made = SafeText.literal_template("at {a}", texts={"a": canary})
    assert canary not in str(made) and canary not in caplog.text


def test_a_safe_text_is_withheld_in_a_names_slot(production: None) -> None:
    made = SafeText.literal_template("at {a}", names={"a": _text("x")})
    assert str(made) == "at <withheld>"


# T2: SafeCount mints only from a listed caller and only for a small exact int.
def test_a_listed_function_mints_a_count_that_prints(fixture: dict[str, Any]) -> None:
    count = fixture["counted"](3)
    assert isinstance(count, SafeCount) and str(count) == "3"
    made = fixture["joined"]({"a": _text("rows")}, {"n": count})
    assert str(made) == "rows has 3"


@pytest.mark.parametrize("n", [0, 10**15])
def test_the_count_bounds_are_inclusive(fixture: dict[str, Any], n: int) -> None:
    assert str(fixture["counted"](n)) == str(n)


def test_an_unlisted_function_cannot_mint_a_count(
    fixture: dict[str, Any], production: None
) -> None:
    assert fixture["uncounted"](3) is WITHHELD
    with pytest.raises(TypeError):
        _safe_text._set_strict(True)
        try:
            fixture["uncounted"](3)
        finally:
            _safe_text._set_strict(False)


class _IntSub(int):
    pass


@pytest.mark.parametrize(
    "bad", [True, False, -1, 3.0, "3", _IntSub(3), 10**15 + 1, None, b"3"], ids=repr
)
def test_a_count_needs_an_exact_int_in_range(
    fixture: dict[str, Any], production: None, bad: object
) -> None:
    assert fixture["counted"](bad) is WITHHELD


def test_a_bad_count_raises_under_strict_without_the_value(fixture: dict[str, Any]) -> None:
    with pytest.raises(TypeError) as err:
        fixture["counted"](10**15 + 1)
    assert str(10**15 + 1) not in str(err.value)


def test_a_plain_int_in_a_counts_slot_is_withheld(production: None) -> None:
    made = SafeText.literal_template("n={n}", counts={"n": int("42")})
    assert str(made) == "n=<withheld>"


def test_a_count_in_a_names_slot_is_withheld(fixture: dict[str, Any], production: None) -> None:
    made = SafeText.literal_template("n={n}", names={"n": fixture["counted"](3)})
    assert str(made) == "n=<withheld>"


def test_a_direct_count_construction_is_refused(production: None) -> None:
    assert SafeCount("3") is WITHHELD


# T3: a slot named in two mappings is ambiguous, whichever pair it is.
@pytest.mark.parametrize("pair", [("texts", "counts"), ("texts", "names"), ("counts", "paths")])
def test_a_slot_named_in_two_mappings_is_withheld(
    fixture: dict[str, Any], production: None, pair: tuple[str, str]
) -> None:
    values: dict[str, Any] = {
        "texts": _text("t"),
        "counts": fixture["counted"](1),
        "names": fixture["named"]("orders"),
        "paths": None,
    }
    kwargs = {kind: {"s": values[kind]} for kind in pair}
    assert str(SafeText.literal_template("at {s}", **kwargs)) == "at <withheld>"


# T4: clipped keeps the first `limit` characters and adds an ellipsis.
def test_clipped_text_that_fits_is_equal() -> None:
    source = _text("abcdef")
    assert source.clipped(6) == source
    assert source.clipped(500) == source


def test_clipped_text_over_the_limit_keeps_the_head_and_adds_dots() -> None:
    source = _text("abcdef")
    clipped = source.clipped(3)
    assert str(clipped) == "abc..."
    assert type(clipped) is SafeText
    assert str(source) == "abcdef"


def test_clipped_matches_the_cli_rule_for_500_characters() -> None:
    long = _text("x" * 600)
    assert str(long.clipped(500)) == "x" * 500 + "..."


@pytest.mark.parametrize("limit", [0, -1, True, "5", 2.0, None])
def test_a_bad_clip_limit_is_refused(production: None, limit: object) -> None:
    assert _text("abcdef").clipped(limit) is WITHHELD  # type: ignore[arg-type]


def test_a_bad_clip_limit_raises_under_strict() -> None:
    with pytest.raises(TypeError):
        _text("abcdef").clipped(0)


# T5: a count survives the engine's process pool.
def test_a_count_round_trips_through_pickle(fixture: dict[str, Any]) -> None:
    count = fixture["counted"](7)
    again = pickle.loads(pickle.dumps(count))  # noqa: S301
    assert type(again) is SafeCount and again == count and str(again) == "7"


def test_a_count_is_equal_only_to_a_count_and_prints_no_text_in_a_repr(
    fixture: dict[str, Any],
) -> None:
    count = fixture["counted"](7)
    assert count != _text("7")
    assert repr(count) == "SafeCount(<text>)"
    assert SafeName.identifier is not None  # the name builder is untouched
