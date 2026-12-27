"""Where an IBAN stands in free text.

A match is the union of two readings. Neither asks what stands directly before or after a number,
so one glued to a word, a digit or a second number is still found.

* The country's length. A head (two letters, two digits, anywhere, in either case) is followed by
  exactly as many letters and digits as the IBAN registry gives the country, with any short run of
  whitespace between them, and `stdnum.iban` accepts the structure and mod 97. Capital letters or a
  digit may follow directly. Heads are tried from left to right, and the search goes on behind a
  match.
* A run of capitals, digits and whitespace of any IBAN length that passes `_iban_valid` (mod 97
  and an IBAN country), even where the registry's length or structure says otherwise.

Established methodology: the SWIFT IBAN registry (ISO 13616) as shipped by python-stdnum, which
also supplies the ISO 7064 mod-97 and structure check. The national check digits some countries add
are not asked for.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator

from stdnum import iban, numdb

from decoy_engine.detection._patterns import _IBAN_RE
from decoy_engine.detection._validators import _iban_valid

_HEAD = re.compile(r"[A-Za-z]{2}\d{2}")
# The longest run of whitespace read between two characters of a number, which bounds the time.
_MAX_GAP = 30
# Turns a (start, end) pair back into a match object.
_ANY = re.compile(r"(?s).+")


@functools.cache
def _country_rule(country: str) -> re.Pattern[str] | None:
    """The pattern of one country's IBAN, or None for a country the registry does not list."""
    bban = numdb.get("iban").info(country)[0][1].get("bban")
    if not bban:
        return None
    length = sum(int(count) for count in re.findall(r"([0-9]+)!", bban))
    return re.compile(rf"{_HEAD.pattern}(?:\s{{0,{_MAX_GAP}}}[A-Za-z0-9]){{{length}}}")


def _at_country_length(text: str) -> Iterator[tuple[int, int]]:
    position = 0
    while head := _HEAD.search(text, position):
        rule = _country_rule(head[0][:2].upper())
        match = rule.match(text, head.start()) if rule else None
        if match and iban.is_valid("".join(match[0].split()).upper(), check_country=False):
            yield match.span()
            position = match.end()
        else:
            position = head.start() + 1


def _capital_runs(text: str) -> Iterator[tuple[int, int]]:
    for match in _IBAN_RE.finditer(text):
        if _iban_valid(match[0]):
            yield match.start(), match.start() + len(match[0].rstrip())


class IbanSpans:
    """The IBAN matches of a text, offered through the `finditer` of a compiled pattern."""

    pattern = _HEAD.pattern
    flags = _HEAD.flags

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        exact = list(_at_country_length(text))
        # A run that only restates characters of exact matches adds nothing and would join two.
        covered = {i for start, end in exact for i in range(start, end)}
        runs = [
            (start, end)
            for start, end in _capital_runs(text)
            if any(i not in covered and not text[i].isspace() for i in range(start, end))
        ]
        spans: list[tuple[int, int]] = []
        for start, end in sorted(exact + runs):
            if spans and start < spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], end))
            else:
                spans.append((start, end))
        yield from (found for span in spans if (found := _ANY.match(text, *span)))


IBAN_SPANS = IbanSpans()
