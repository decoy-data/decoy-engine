"""The overlap sweep shared by `iter_spans` and the native span merge.

Candidates are sorted by `(start, -length)` and swept left to right. A candidate that starts at or
after the previous end is kept whole. One that lies wholly inside the previous span is dropped.

A candidate that starts inside the previous span and ends after it is the third case.
`keep_partial_tails=False` drops it, which leaves the text past the previous span in the output:
"555-867-5309 42 Oak Street" kept the phone span and let the street address through. With
`keep_partial_tails=True` the uncovered part `(last_end, end)` is kept under the candidate's own
detector id, so every character inside any candidate lands in some resolved span. `text_redact`
and `text_mask` both pass True. The kept part is a `ClippedSpan`, which `text_mask` replaces with
its redact token instead of a format strategy.

Established methodology: Microsoft Presidio's anonymizer resolves a partial overlap between two
entities by anonymizing each of them in turn, so no part of either survives. This is the same
outcome, expressed as a span split.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def resolve_span_overlaps(
    candidates: Iterable[Any], text: str, *, keep_partial_tails: bool = False
) -> list[Any]:
    """Return the start-ordered, non-overlapping spans for `candidates` over `text`.

    `candidates` are `Span`-shaped (`detector_id`, `start`, `end`, `matched_text`). The sort is
    stable, so an exact tie keeps the order the caller built them in.
    """
    from decoy_engine.detection._clipped_span import ClippedSpan  # detectors imports this module

    ordered = sorted(candidates, key=lambda s: (s.start, -(s.end - s.start)))
    out: list[Any] = []
    last_end = -1
    for s in ordered:
        if s.start >= last_end:
            out.append(s)
            last_end = s.end
        elif keep_partial_tails and s.end > last_end:
            out.append(ClippedSpan(s.detector_id, last_end, s.end, text[last_end : s.end]))
            last_end = s.end
    return out
