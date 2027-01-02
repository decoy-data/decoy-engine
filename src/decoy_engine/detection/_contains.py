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

from decoy_engine._arrow_types import is_text, is_text_or_view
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


# What one pass reads at a time: rows, and value bytes (a single longer cell is its own pass).
# Every array a pass builds is at most this size, so the memory of a count does not grow with
# the chunk.
_SLICE_ROWS = 50_000
_SLICE_BYTES = 4 << 20


def count_holding_rows(values: pa.Array | pa.ChunkedArray) -> dict[str, int]:
    """The rows of `values` that hold an e-mail address, and those that hold an IBAN.

    `values` is a text array (`string`, `large_string`, `string_view`) or a dictionary of one;
    any other type holds none. A kind with no row is left out. The counts are those of
    `contains_email` and `contains_iban` on each cell, found in Arrow where a pattern can answer.
    """
    chunks = values.chunks if isinstance(values, pa.ChunkedArray) else [values]
    rows = {"email": 0, "iban": 0}
    for chunk in chunks:
        if pa.types.is_dictionary(chunk.type):
            if is_text_or_view(chunk.type.value_type):
                for kind, holding in _holding_dictionary(chunk).items():
                    rows[kind] += holding
        elif is_text_or_view(chunk.type):
            for part in _slices(chunk):
                for kind, holds in _holding(part).items():
                    rows[kind] += int(holds.sum())
    return {kind: count for kind, count in rows.items() if count}


def _slices(text: pa.Array) -> Iterator[pa.Array]:
    """`text` in parts of bounded rows and bytes, each as `string` or `large_string`."""
    for first in range(0, len(text), _SLICE_ROWS):
        block = text.slice(first, _SLICE_ROWS)
        sizes = np.cumsum(_lengths(block), dtype=np.int64)
        start = 0
        while start < len(block):
            taken = int(sizes[start - 1]) if start else 0
            end = int(np.searchsorted(sizes, taken + _SLICE_BYTES, side="right"))
            end = max(end, start + 1)
            part = block.slice(start, end - start)
            yield part.cast(pa.large_string()) if not is_text(part.type) else part
            start = end


def _lengths(block: pa.Array) -> np.ndarray:
    """The byte length of each cell. Arrow has no length kernel for views, so they are read from
    the view buffer: 16 bytes a cell, the length in the first four."""
    if is_text(block.type):
        lengths = pc.binary_length(block)  # type: ignore[attr-defined, unused-ignore]
        return pc.fill_null(lengths, 0).to_numpy(zero_copy_only=False)  # type: ignore[no-any-return, unused-ignore]
    views = np.frombuffer(block.buffers()[1], dtype=np.int32)
    return views[block.offset * 4 : (block.offset + len(block)) * 4 : 4]


def _holding(text: pa.Array) -> dict[str, np.ndarray]:
    """Which cells of the bounded `text` hold each kind, as boolean arrays."""
    # Arrow's engine takes linear time, and the e-mail pattern needs nothing it lacks.
    email = pc.match_substring_regex(text, _EMAIL_AT_RE.pattern)  # type: ignore[attr-defined, unused-ignore]
    return {
        "email": pc.fill_null(email, False).to_numpy(zero_copy_only=False),
        "iban": _iban_cells(text),
    }


def _holding_dictionary(chunk: pa.DictionaryArray) -> dict[str, int]:
    """Rows of a dictionary array by kind: each entry is asked once, then the rows are counted."""
    asked: dict[str, list[np.ndarray]] = {"email": [], "iban": []}
    for part in _slices(chunk.dictionary):
        for kind, holds in _holding(part).items():
            asked[kind].append(holds)
    found = {kind: np.concatenate(parts) for kind, parts in asked.items() if parts}
    rows = dict.fromkeys(("email", "iban"), 0)
    for first in range(0, len(chunk.indices), _SLICE_ROWS):
        block = chunk.indices.slice(first, _SLICE_ROWS)
        valid = block.is_valid().to_numpy(zero_copy_only=False)
        at = pc.fill_null(block, 0).to_numpy(zero_copy_only=False)
        for kind, holds in found.items():
            rows[kind] += int(np.count_nonzero(holds[at] & valid))
    return rows


def _iban_cells(text: pa.Array) -> np.ndarray:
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
    cells = text.take(pa.array(candidates, type=pa.int64())).to_pylist()
    found[candidates] = [IBAN_SPANS.found_in(cell) for cell in cells]
    return found


__all__ = [
    "EMAIL_SPANS",
    "EmailSpans",
    "SpanSource",
    "contains_email",
    "contains_iban",
    "count_holding_rows",
]
