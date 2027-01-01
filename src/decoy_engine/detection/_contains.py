"""Whether a text holds an e-mail address or an IBAN, and where the e-mail addresses are.

`_EMAIL_RE.finditer` starts a match at every character, so a long run with no match costs the
square of its length. `_EMAIL_AT_RE` finds the same matches from one character before the sign;
the rest of the local part is then taken to the left. The hits are those of `_EMAIL_RE.finditer`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.detection._iban_spans import (
    HEAD_RE2,
    IBAN_SPANS,
    SPACES_RE2,
    IbanSpans,
    compact_re2,
)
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
    return IBAN_SPANS.found_in(text)


# Candidates made into Python text at a time, which bounds the memory they take.
_SLICE = 50_000


def count_holding_rows(values: pa.Array | pa.ChunkedArray) -> dict[str, int]:
    """The rows of `values` that hold an e-mail address, and those that hold an IBAN.

    `values` is a string, large_string or dictionary-of-text array; any other type holds none.
    A kind with no row is left out. The counts are those of `contains_email` and `contains_iban`
    on each cell, found in Arrow where a pattern can answer.
    """
    chunks = values.chunks if isinstance(values, pa.ChunkedArray) else [values]
    rows = {"email": 0, "iban": 0}
    for chunk in chunks:
        indices = None
        if pa.types.is_dictionary(chunk.type):
            chunk, indices = chunk.dictionary, chunk.indices
        if not (pa.types.is_string(chunk.type) or pa.types.is_large_string(chunk.type)):
            continue
        # Arrow's engine takes linear time, and the e-mail pattern needs nothing it lacks.
        email = pc.match_substring_regex(chunk, _EMAIL_AT_RE.pattern)  # type: ignore[attr-defined, unused-ignore]
        for kind, holds in (("email", email), ("iban", _iban_cells(chunk))):
            per_row = holds if indices is None else holds.take(indices)
            rows[kind] += pc.sum(per_row).as_py() or 0  # type: ignore[attr-defined, unused-ignore]
    return {kind: count for kind, count in rows.items() if count}


def _iban_cells(text: pa.Array) -> pa.Array:
    """Which cells of `text` hold an IBAN. Only the cells with an IBAN start are read in Python."""
    found = np.zeros(len(text), dtype=bool)
    starts = pc.fill_null(pc.match_substring_regex(text, HEAD_RE2), False)  # type: ignore[attr-defined, unused-ignore]
    candidates = np.flatnonzero(starts.to_numpy(zero_copy_only=False))
    # Ordinary text has many starts ("day 12"), and few that name a country.
    if len(candidates):
        named_at = text.take(pa.array(candidates, type=pa.int64()))
        compact = pc.replace_substring_regex(named_at, SPACES_RE2, "")  # type: ignore[attr-defined, unused-ignore]
        named = pc.match_substring_regex(compact, compact_re2())  # type: ignore[attr-defined, unused-ignore]
        candidates = candidates[named.to_numpy(zero_copy_only=False)]
    for first in range(0, len(candidates), _SLICE):
        at = candidates[first : first + _SLICE]
        found[at] = [
            IBAN_SPANS.found_in(cell)
            for cell in text.take(pa.array(at, type=pa.int64())).to_pylist()
        ]
    return pa.array(found, type=pa.bool_())


__all__ = [
    "EMAIL_SPANS",
    "EmailSpans",
    "SpanSource",
    "contains_email",
    "contains_iban",
    "count_holding_rows",
]
