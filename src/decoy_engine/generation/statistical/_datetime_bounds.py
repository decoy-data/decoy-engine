"""The one admission of a fitted datetime's `min` and `max` bound.

Window admission, the plan-compile check and the sampler all read the bound through this module,
so a bound one of them accepts is a bound every other accepts, on every Python version. A bound
the sampler cannot hold is refused before any draw:

- more than microsecond precision: Python 3.10 refuses the text and 3.11 truncates it, which put
  a draw below the fitted minimum;
- a UTC offset: an aware bound cannot be compared with the naive draw, so the draw failed with an
  uncoded ``TypeError``.

Messages name the bound (`min` or `max`) and never its value.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from typing import Any


class BoundProblem(Enum):
    """Why a fitted datetime bound cannot be sampled. The value is the refusal's own text."""

    UNPARSEABLE = "datetime {bound} is missing or unparseable"
    AWARE = "timezone-aware datetime bound"
    PRECISION = "datetime {bound} has more than microsecond precision"

    def text(self, bound: str) -> str:
        return self.value.format(bound=bound)


# A fraction of more than six digits on the clock part of the text.
_FINE_FRACTION = re.compile(r"[T ]\d{2}:\d{2}:\d{2}[.,]\d{7,}")


def bound_problem(stats: Mapping[str, Any], bound: str) -> BoundProblem | None:
    """What stops `stats[bound]` from being sampled, or None when it can be."""
    if bound not in stats:
        return BoundProblem.UNPARSEABLE
    text = str(stats[bound])
    if _FINE_FRACTION.search(text) is not None:
        return BoundProblem.PRECISION
    if text.endswith(("Z", "z")):
        return BoundProblem.AWARE  # Python 3.10 cannot parse the suffix; 3.11 reads it as UTC
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return BoundProblem.UNPARSEABLE
    return BoundProblem.AWARE if parsed.tzinfo is not None else None


def parse_bound(stats: Mapping[str, Any], bound: str) -> datetime:
    """The naive datetime of an admitted bound. Call only after `bound_problem` returned None."""
    return datetime.fromisoformat(str(stats[bound]))
