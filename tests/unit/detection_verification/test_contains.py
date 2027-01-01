"""`contains_email` and `contains_iban`: the detectors' own hits, found without a slow search.

Values are made up.
"""

from __future__ import annotations

import re
import string
import time

import pyarrow as pa
import pyarrow.compute as pc
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.detection import contains_email, contains_iban, count_holding_rows
from decoy_engine.detection._iban_spans import (
    HEAD_RE2,
    IBAN_SPANS,
    _country_rule,
    compact_re2,
)
from decoy_engine.detection._patterns import _EMAIL_RE
from decoy_engine.detection._validators import _IBAN_COUNTRIES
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
    # The last two characters are not zeros, so the first 22 do not check out on their own.
    bban = "0" * 18 + "37"
    check = 98 - int(bban + "131400") % 97
    text = f"DE{check:02d}{bban}"
    assert list(IBAN_SPANS.finditer(text))
    assert contains_iban(text)


def _per_cell(cells: list[str | None]) -> dict[str, int]:
    found = {
        "email": sum(1 for c in cells if c is not None and contains_email(c)),
        "iban": sum(1 for c in cells if c is not None and contains_iban(c)),
    }
    return {kind: rows for kind, rows in found.items() if rows}


def _arrays(cells: list[str | None]) -> dict[str, pa.Array | pa.ChunkedArray]:
    text = pa.array(cells, type=pa.string())
    return {
        "string": text,
        "large_string": pa.array(cells, type=pa.large_string()),
        "dictionary": text.dictionary_encode(),
        "chunked": pa.chunked_array([text[: len(cells) // 2], text[len(cells) // 2 :]]),
        "sliced": pa.array(["a@b.cc", *cells], type=pa.string())[1:],
    }


_CELL = st.one_of(
    st.none(),
    st.text(alphabet=_EMAIL_ALPHABET, max_size=40),
    st.lists(st.sampled_from(_EMAIL_PIECES), max_size=12).map("".join),
    st.lists(st.sampled_from(_IBAN_PIECES), max_size=6).map("".join),
    st.sampled_from(
        [
            "DE89\u00a03704\u20000044\u30000532013000",
            "DE89\x1c370400440532013000",
            "DE\u0668\u0669370400440532013000",
        ]
    ),
)


@settings(max_examples=300, deadline=None)
@given(st.lists(_CELL, max_size=12))
def test_rows_of_an_array_are_those_of_its_cells(cells: list[str | None]) -> None:
    for name, values in _arrays(cells).items():
        assert count_holding_rows(values) == _per_cell(cells), name


def test_planted_values_are_counted_in_every_array_type() -> None:
    cells = ["a@example.test", *_IBANS, "x@y", None, "plain", "a@example.test"]
    for name, values in _arrays(cells).items():
        assert count_holding_rows(values) == {"email": 2, "iban": 3}, name


def test_a_column_that_is_not_text_holds_none() -> None:
    assert count_holding_rows(pa.array([1, 2])) == {}
    assert count_holding_rows(pa.array([None, None])) == {}
    assert count_holding_rows(pa.array([1, 1]).dictionary_encode()) == {}


def test_the_arrow_search_for_an_iban_start_sees_every_space_and_digit() -> None:
    chars = [chr(c) for c in range(0x110000) if not 0xD800 <= c <= 0xDFFF]
    spaces = [c for c in chars if re.match(r"\s", c)]
    digits = [c for c in chars if re.match(r"\d", c)]
    heads = pa.array([f"DE{c}89" for c in spaces] + [f"DE8{d}" for d in digits])
    assert pc.all(pc.match_substring_regex(heads, HEAD_RE2)).as_py()


def test_the_narrow_arrow_condition_knows_every_country_of_both_readings() -> None:
    pairs = [a + b for a in string.ascii_uppercase for b in string.ascii_uppercase]
    countries = [c for c in pairs if c in _IBAN_COUNTRIES or _country_rule(c)]
    assert len(countries) > 60
    texts = pa.array([f"{c.lower()}00{'A' * 11}" for c in countries])
    assert pc.all(pc.match_substring_regex(texts, compact_re2())).as_py()
