"""Where an IBAN stands in free text.

A match is the union of two readings. Neither asks what stands directly before or after a number,
so one glued to a word, a digit or a second number is still found.

* The country's length. A head (two letters, two digits, anywhere, in either case) is followed by
  exactly as many letters and digits as the IBAN registry gives the country, and `stdnum.iban`
  accepts the structure and mod 97. Up to 30 whitespace characters may stand between any two
  characters, those of the head included. Capital letters or a digit may follow directly. Every
  head is tried, one that stands inside an earlier match too.
* A run of capitals, digits and whitespace of any IBAN length that passes `_iban_valid` (mod 97
  and an IBAN country), even where the registry's length or structure says otherwise.

Matches that overlap are one span; matches that only touch stay two.

Established methodology: the SWIFT IBAN registry (ISO 13616) as shipped by python-stdnum, which
also supplies the ISO 7064 mod-97 and structure check. The national check digits some countries add
are not asked for.
"""

from __future__ import annotations

import functools
import re
import string
from collections.abc import Iterator

from stdnum import iban, numdb

from decoy_engine.detection._patterns import _IBAN_RE
from decoy_engine.detection._validators import _IBAN_COUNTRIES, _iban_valid

# The longest run of whitespace read between two characters of a number, which bounds the time.
_MAX_GAP = 30
_GAP = rf"\s{{0,{_MAX_GAP}}}"


def _head(space: str, digit: str) -> str:
    """The pattern of the start of an IBAN: two letters and two digits, spaces allowed between."""
    return f"{space}{{0,{_MAX_GAP}}}".join(("[A-Za-z]", "[A-Za-z]", digit, digit))


_HEAD = re.compile(_head(r"\s", r"\d"))
# `_HEAD` for a search over an Arrow array. Arrow's engine reads `\s` and `\d` as ASCII, so the
# classes name what a Python `str` pattern matches. Every hit of either reading has such a head.
_SPACE_RE2 = r"[\t-\r\x1c-\x20\x{85}\x{a0}\p{Z}]"
HEAD_RE2 = _head(_SPACE_RE2, r"\p{Nd}")
SPACES_RE2 = f"{_SPACE_RE2}+"


@functools.cache
def compact_re2() -> str:
    """A narrower condition, for a text whose whitespace is taken out: a country that issues
    IBANs, two digits and eleven more characters. The shortest IBAN has fifteen."""
    countries = [
        a + b
        for a in string.ascii_uppercase
        for b in string.ascii_uppercase
        if a + b in _IBAN_COUNTRIES or _country_rule(a + b)
    ]
    return rf"(?i:{'|'.join(countries)})\p{{Nd}}{{2}}[A-Za-z0-9]{{11}}"


# Turns a (start, end) pair back into a match object.
_ANY = re.compile(r"(?s).+")


@functools.cache
def _country_rule(country: str) -> re.Pattern[str] | None:
    """The pattern of one country's IBAN, or None for a country the registry does not list."""
    bban = numdb.get("iban").info(country)[0][1].get("bban")
    if not bban:
        return None
    length = sum(int(count) for count in re.findall(r"([0-9]+)!", bban))
    return re.compile(rf"{_HEAD.pattern}(?:{_GAP}[A-Za-z0-9]){{{length}}}")


def _at_country_length(text: str) -> Iterator[tuple[int, int]]:
    position = 0
    while head := _HEAD.search(text, position):
        rule = _country_rule("".join(head[0].split())[:2].upper())
        match = rule.match(text, head.start()) if rule else None
        if match and iban.is_valid("".join(match[0].split()).upper(), check_country=False):
            yield match.span()
        position = head.start() + 1


def _merged(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The spans in order, those that overlap joined."""
    joined: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if joined and start < joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def _capital_runs(text: str) -> Iterator[tuple[int, int]]:
    for match in _IBAN_RE.finditer(text):
        if _iban_valid(match[0]):
            yield match.start(), match.start() + len(match[0].rstrip())


class IbanSpans:
    """The IBAN matches of a text, offered through the `finditer` of a compiled pattern."""

    pattern = _HEAD.pattern
    flags = _HEAD.flags

    def found_in(self, text: str) -> bool:
        """Whether `finditer` would yield a match. It stops at the first candidate."""
        return (
            next(_at_country_length(text), None) is not None
            or next(_capital_runs(text), None) is not None
        )

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        exact = list(_at_country_length(text))
        # A run that only restates characters of exact matches adds nothing and would join two.
        covered = {i for start, end in _merged(exact) for i in range(start, end)}
        runs = [
            (start, end)
            for start, end in _capital_runs(text)
            if any(i not in covered and not text[i].isspace() for i in range(start, end))
        ]
        spans = _merged(exact + runs)
        yield from (found for span in spans if (found := _ANY.match(text, *span)))


IBAN_SPANS = IbanSpans()
