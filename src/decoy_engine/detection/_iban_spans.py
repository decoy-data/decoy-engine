"""Where an IBAN stands in free text.

An IBAN has one length per country, so the text after the head is not guessed at: the matcher takes
exactly the length the IBAN registry gives the country, compact or with single spaces between
groups, and asks `stdnum.iban` whether that is valid. Whatever follows does not change the result,
as long as it is not a letter or a digit that would make the number longer.

Established methodology: the SWIFT IBAN registry (ISO 13616) as shipped by python-stdnum, which
also supplies the ISO 7064 mod-97 and structure check. The national check digits some countries add
are not asked for: a number with the right shape and mod-97 is treated as an IBAN.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator

from stdnum import iban, numdb

# Two letters and two digits that do not continue a longer run of letters or digits.
_HEAD = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{2}[0-9]{2}")


@functools.cache
def _country_rule(country: str) -> re.Pattern[str] | None:
    """The pattern of one country's IBAN, or None for a country the registry does not list."""
    bban = numdb.get("iban").info(country)[0][1].get("bban")
    if not bban:
        return None
    length = sum(int(count) for count in re.findall(r"([0-9]+)!", bban))
    return re.compile(rf"{_HEAD.pattern}(?: ?[A-Za-z0-9]){{{length}}}(?![A-Za-z0-9])")


class IbanSpans:
    """The IBAN matches of a text, offered through the `finditer` of a compiled pattern."""

    pattern = _HEAD.pattern
    flags = _HEAD.flags

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        for head in _HEAD.finditer(text):
            rule = _country_rule(head[0][:2].upper())
            match = rule.match(text, head.start()) if rule else None
            if match and iban.is_valid(match[0], check_country=False):
                yield match


IBAN_SPANS = IbanSpans()
