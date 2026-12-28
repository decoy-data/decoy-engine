"""The `letter_case` map: the four words cell by cell, and its two properties over Unicode.

The words are full Unicode case mapping without a locale (Unicode Standard, section 3.13). A word
of `title` ends at any character that is not a letter, a digit or a mark inside it, the rule of
PostgreSQL `initcap` and Oracle `INITCAP`.
"""

from __future__ import annotations

import sys

import pytest

from decoy_engine.contracts.letter_case import LETTER_CASES, apply_letter_case
from decoy_engine.internal.cell_text import fold_text

_ROWS = [
    ("O'Neill", "O'NEILL", "o'neill", "O'Neill", "O'neill"),
    ("John\u2019s", "JOHN\u2019S", "john\u2019s", "John\u2019S", "John\u2019s"),
    ("mc\u02bca", "MC\u02bcA", "mc\u02bca", "Mc\u02bcA", "Mc\u02bca"),
    ("SMITH-JONES", "SMITH-JONES", "smith-jones", "Smith-Jones", "Smith-jones"),
    ("McDonald", "MCDONALD", "mcdonald", "Mcdonald", "Mcdonald"),
    ("3rd street", "3RD STREET", "3rd street", "3rd Street", "3rd Street"),
    ("12 MAIN ST.", "12 MAIN ST.", "12 main st.", "12 Main St.", "12 Main st."),
    ("a_b@c.de", "A_B@C.DE", "a_b@c.de", "A_B@C.De", "A_b@c.de"),
    ("stra\u00dfe", "STRASSE", "stra\u00dfe", "Stra\u00dfe", "Stra\u00dfe"),
    ("\u039f\u0394\u039f\u03a3", "\u039f\u0394\u039f\u03a3", "\u03bf\u03b4\u03bf\u03c2",
     "\u039f\u03b4\u03bf\u03c2", "\u039f\u03b4\u03bf\u03c2"),
    ("\u01c6ep", "\u01c4EP", "\u01c6ep", "\u01c5ep", "\u01c5ep"),
    ("\u0130zmir", "\u0130ZMIR", "i\u0307zmir", "I\u0307zmir", "I\u0307zmir"),
    ("ibrahim", "IBRAHIM", "ibrahim", "Ibrahim", "Ibrahim"),
    ("e\u0301mile zola", "E\u0301MILE ZOLA", "e\u0301mile zola", "E\u0301mile Zola",
     "E\u0301mile zola"),
    ("", "", "", "", ""),
]  # fmt: skip


@pytest.mark.parametrize("row", _ROWS, ids=[ascii(r[0]) for r in _ROWS])
def test_each_word_cell_by_cell(row: tuple[str, ...]) -> None:
    source, *wanted = row
    assert [apply_letter_case(source, word) for word in LETTER_CASES] == wanted


def test_the_words_are_the_four() -> None:
    assert LETTER_CASES == ("upper", "lower", "title", "sentence")


# A ypogegrammi letter, then a mark that sorts before it: `str.upper` alone would turn the mark's
# order around.
_YPOGEGRAMMI = ["\u1f8b\u0613", "\u1fb3\u0301", "a\u0345\u0323", "\u1fc7\u0313x"]


@pytest.mark.parametrize("text", _YPOGEGRAMMI, ids=ascii)
def test_a_ypogegrammi_keeps_its_marks_in_order(text: str) -> None:
    for word in LETTER_CASES:
        assert fold_text(apply_letter_case(text, word)) == fold_text(text), word


@pytest.mark.parametrize("word", LETTER_CASES)
def test_over_every_code_point_the_map_settles_and_folds_like_its_source(word: str) -> None:
    moved, unsettled = [], []
    for code in range(sys.maxunicode + 1):
        if 0xD800 <= code <= 0xDFFF:
            continue
        for text in (chr(code), "a" + chr(code), chr(code) + "\u0345\u0301"):
            cased = apply_letter_case(text, word)
            if fold_text(cased) != fold_text(text):
                moved.append(ascii(text))
            if apply_letter_case(cased, word) != cased:
                unsettled.append(ascii(text))
    assert (moved[:5], unsettled[:5]) == ([], [])
