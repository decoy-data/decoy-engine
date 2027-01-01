"""Whether a text holds an e-mail address or an IBAN, and where the e-mail addresses are.

`_EMAIL_RE.finditer` starts a match at every character, so a long run with no match costs the
square of its length. A match holds exactly one `@`, so it is enough to try the pattern once at
each `@`, on the run of address characters around it. The hits are those of `finditer`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from decoy_engine.detection._iban_spans import IbanSpans, _at_country_length, _capital_runs
from decoy_engine.detection._patterns import _EMAIL_RE

# The two character classes of `_EMAIL_RE`, before and after the `@`.
_LOCAL = re.compile(r"[A-Za-z0-9._%+-]")
_DOMAIN_RUN = re.compile(r"[A-Za-z0-9.-]*")


def _email_matches(text: str) -> Iterator[re.Match[str]]:
    """What `_EMAIL_RE.finditer(text)` yields, in time linear in the length of `text`."""
    taken = 0  # where the last match ended: the next one starts no earlier
    at = text.find("@")
    while at >= 0:
        start = at
        while start > taken and _LOCAL.match(text, start - 1):
            start -= 1
        if start < at:
            run_end = _DOMAIN_RUN.match(text, at + 1).end()  # type: ignore[union-attr]
            found = _EMAIL_RE.match(text, start, run_end)
            if found:
                taken = found.end()
                yield found
        at = text.find("@", at + 1)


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
    return next(_email_matches(text), None) is not None


def contains_iban(text: str) -> bool:
    """True when the `iban` detector has a hit in `text`. It stops at the first one."""
    return (
        next(_at_country_length(text), None) is not None
        or next(_capital_runs(text), None) is not None
    )


__all__ = ["EMAIL_SPANS", "EmailSpans", "SpanSource", "contains_email", "contains_iban"]
