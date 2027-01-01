"""`contains_email` and `contains_iban`: the detectors' own hits, found without a slow search.

Values are made up.
"""

from __future__ import annotations

import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.detection import contains_email, contains_iban
from decoy_engine.detection._iban_spans import IBAN_SPANS
from decoy_engine.detection._patterns import _EMAIL_RE
from decoy_engine.detection.detectors import iter_spans

# The characters the e-mail pattern tells apart, and some it does not know.
_EMAIL_ALPHABET = "aZ09.@-_%+ \t\néß,;<>\"'"
_EMAIL_PIECES = ["@", ".", "..", "a", "bc", "x1", "-", "_", " ", "é", "@@", ".co", "%", "+"]
_IBANS = ["DE89370400440532013000", "GB29NWBK60161331926819", "de89 3704 0044 0532 0130 00"]
_IBAN_PIECES = [*_IBANS, "DE", "89", "3704", " ", "A", "z", "0", "\t", "GB29 NWBK", "XX99", "."]


def _email_matches(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _EMAIL_RE.finditer(text)]


def _detected(text: str) -> list[tuple[int, int]]:
    return [(s.start, s.end) for s in iter_spans(text, ["email"])]


@settings(max_examples=1500, deadline=None)
@given(
    st.one_of(
        st.text(alphabet=_EMAIL_ALPHABET, max_size=60),
        st.lists(st.sampled_from(_EMAIL_PIECES), max_size=30).map("".join),
    )
)
def test_email_hits_are_those_of_the_pattern(text: str) -> None:
    assert _detected(text) == _email_matches(text)
    assert contains_email(text) is bool(_email_matches(text))


@pytest.mark.parametrize(
    "text",
    [
        "a@" + "b" * 255 + ".cc",
        "x" * 200 + "@example.test",
        "a@b.cc@d.ee",
        "a@b.ccd@e.ff",
        "a@b.c1.dd",
        "a@.cc",
        "a@b..cc",
        "éa@b.cc",
        '"a b"@b.cc',
        "first.last+tag@sub.example.test, second@example.test",
        "a@b.cc.",
        "a@b.cc-1",
    ],
)
def test_email_hits_at_the_boundaries(text: str) -> None:
    assert _detected(text) == _email_matches(text)
    assert contains_email(text) is bool(_email_matches(text))


@settings(max_examples=600, deadline=None)
@given(st.lists(st.sampled_from(_IBAN_PIECES), max_size=8).map("".join))
def test_iban_answer_is_that_of_the_detector(text: str) -> None:
    assert contains_iban(text) is bool(list(IBAN_SPANS.finditer(text)))


@pytest.mark.parametrize("iban", _IBANS)
def test_an_iban_is_found_inside_text(iban: str) -> None:
    assert contains_iban(f"pay to {iban} today")
    assert contains_iban(f"x{iban}y1")


def test_text_without_either_has_neither() -> None:
    assert not contains_email("call me at home") and not contains_iban("call me at home")
    assert not contains_email("") and not contains_iban("")


_LONG = 1_000_000


@pytest.mark.serial  # it reads the clock
@pytest.mark.parametrize(
    "text",
    [
        "a" * _LONG,
        "a" * _LONG + "@",
        "a@" + "a." * (_LONG // 2) + "1",
        "a@" * (_LONG // 2),
        "DE12" * (_LONG // 4),
        "D E 1 2 " * (_LONG // 8),
    ],
    ids=["letters", "letters-then-at", "domain-dots", "many-at", "heads", "spaced-heads"],
)
def test_a_very_long_cell_takes_seconds_not_minutes(text: str) -> None:
    start = time.perf_counter()
    contains_email(text)
    contains_iban(text)
    iter_spans(text, ["email"])
    assert time.perf_counter() - start < 30


def test_an_address_does_not_take_characters_of_the_one_before_it() -> None:
    text = "a@b.cc1@d.ee"
    assert _detected(text) == _email_matches(text) == [(0, 6), (6, 12)]


def test_an_iban_of_the_wrong_length_for_its_country_is_still_found() -> None:
    # 24 characters with a German head: the registry says 22, the checksum still holds.
    bban = "0" * 20
    check = 98 - int(bban + "131400") % 97
    text = f"DE{check:02d}{bban}"
    assert list(IBAN_SPANS.finditer(text))
    assert contains_iban(text)
