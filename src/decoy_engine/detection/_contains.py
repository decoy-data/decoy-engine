"""Whether a text holds an e-mail address or an IBAN, and where the e-mail addresses are.

`_EMAIL_RE.finditer` starts a match at every character, so a long run with no match costs the
square of its length. `_EMAIL_AT_RE` finds the same matches from one character before the sign;
the rest of the local part is then taken to the left. The hits are those of `_EMAIL_RE.finditer`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from decoy_engine.detection._iban_spans import IbanSpans, _at_country_length, _capital_runs
from decoy_engine.detection._patterns import _EMAIL_AT_RE, _EMAIL_LOCAL_RE, _EMAIL_RE


def _email_matches(text: str) -> Iterator[re.Match[str]]:
    """What `_EMAIL_RE.finditer(text)` yields, in time linear in the length of `text`."""
    taken = 0  # where the last match ended: the next one starts no earlier
    for core in _EMAIL_AT_RE.finditer(text):
        start = core.start()
        while start > taken and _EMAIL_LOCAL_RE.match(text, start - 1):
            start -= 1
        taken = core.end()
        yield _EMAIL_RE.match(text, start, taken)  # type: ignore[misc]


class EmailSpans:
    """The e-mail matches of a text, offered through the `finditer` of a compiled pattern."""

    pattern = _EMAIL_RE.pattern
    flags = _EMAIL_RE.flags

    def finditer(self, text: str) -> Iterator[re.Match[str]]:
        return _email_matches(text)


EMAIL_SPANS = EmailSpans()

# What a span detector searches with: a compiled pattern, or an object with its `finditer`.
SpanSource = re.Pattern[str] | EmailSpans | IbanSpans


def contains_email(text: str) -> bool:
    """True when the `email` detector has a hit in `text`."""
    return _EMAIL_AT_RE.search(text) is not None


def contains_iban(text: str) -> bool:
    """True when the `iban` detector has a hit in `text`. It stops at the first one."""
    return (
        next(_at_country_length(text), None) is not None
        or next(_capital_runs(text), None) is not None
    )


__all__ = ["EMAIL_SPANS", "EmailSpans", "SpanSource", "contains_email", "contains_iban"]
