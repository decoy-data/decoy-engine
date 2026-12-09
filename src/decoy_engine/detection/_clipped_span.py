"""The marker for the uncovered tail of a partly overlapped span.

`text_mask` must tell a clipped tail from a whole match: its format strategies (FPE, synthetic)
key on a whole matched value, and a tail is not one, so the tail takes the redact token. The
subclass keeps `Span` equality so a tail compares equal to the plain `Span` with the same fields.
"""

from __future__ import annotations

from dataclasses import dataclass

from decoy_engine.detection.detectors import Span


@dataclass(frozen=True, eq=False)
class ClippedSpan(Span):
    """A `Span` whose start was moved past the end of an earlier span."""

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Span):
            return NotImplemented
        return (self.detector_id, self.start, self.end, self.matched_text) == (
            other.detector_id,
            other.start,
            other.end,
            other.matched_text,
        )

    __hash__ = Span.__hash__
