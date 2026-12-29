"""The one rule for a bucketize column's effective width.

The handler, the plan compile check and the column-shape rule all call ``resolve_bucketize_width``;
none of them reads ``preset`` or ``width`` itself (``tests/sentry/test_bucketize_width_contract.py``
pins the callers). A known preset gives its width and ``width`` is ignored. This module imports
nothing from the engine.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine._safe_text import SafeText

__all__ = [
    "BUCKETIZE_FORMATS",
    "BUCKETIZE_FORMAT_NAMES",
    "BUCKETIZE_PRESETS",
    "EXACT_INT_BOUND",
    "MAX_EXACT_DECIMAL_WIDTH",
    "is_oversized_integer",
    "is_oversized_integer_width",
    "resolve_bucketize_width",
    "unresolvable_width_field",
]

# The label formats a bucketize column accepts: one list for the handler and the array kernel.
BUCKETIZE_FORMAT_NAMES = (
    SafeText.const("lower"),
    SafeText.const("range"),
    SafeText.const("midpoint"),
)
BUCKETIZE_FORMATS: tuple[str, ...] = tuple(map(str, BUCKETIZE_FORMAT_NAMES))

BUCKETIZE_PRESETS: Mapping[str, int] = {
    "by_year": 1,
    "by_2_years": 2,
    "by_5_years": 5,
    "by_decade": 10,
    "by_century": 100,
    "by_thousand": 1_000,
    "by_ten_thousand": 10_000,
}

# With a decimal of at most 15 digits, a width up to 10**15 keeps the bucket bounds and midpoint
# below 2 * 10**15, inside int64 and below 2**53.
MAX_EXACT_DECIMAL_WIDTH = 10**15

# float64 represents every integer up to 2**53 exactly; beyond it consecutive integers collapse.
# One limit for the bucketize handler and kernel, the top_code handler and the top_code compile
# check: a cap or floor at or past it, or a bucketed value at or past it, cannot be handled exactly.
EXACT_INT_BOUND: int = 2**53


def is_oversized_integer(raw: Any) -> bool:
    """Whether ``raw`` is an integer (not a bool) at or above ``EXACT_INT_BOUND``."""
    return isinstance(raw, int) and not isinstance(raw, bool) and raw >= EXACT_INT_BOUND


def resolve_bucketize_width(provider_config: Mapping[str, Any]) -> int | float | None:
    """The effective bucket width, or None when the config names none.

    A known ``preset`` gives its width. An unknown ``preset`` gives None. With no ``preset``, a
    positive, non-boolean number is the width; anything else gives None. An integer width at or
    above ``EXACT_INT_BOUND`` gives None too: its bucket bounds cannot be held exactly, so the
    handler, the plan check and the array kernel all refuse it by this one rule.
    """
    preset = provider_config.get("preset")
    if preset is not None:
        return BUCKETIZE_PRESETS.get(preset) if isinstance(preset, str) else None
    raw = provider_config.get("width")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    if is_oversized_integer(raw):
        return None
    return raw if raw > 0 else None


def is_oversized_integer_width(provider_config: Mapping[str, Any]) -> bool:
    """Whether the width is a positive integer the resolver refuses only for its size."""
    return provider_config.get("preset") is None and is_oversized_integer(
        provider_config.get("width")
    )


def unresolvable_width_field(provider_config: Mapping[str, Any]) -> str | None:
    """``"preset"`` or ``"width"``, the field that leaves the width unresolved; None when it resolves."""
    if resolve_bucketize_width(provider_config) is not None:
        return None
    return "preset" if provider_config.get("preset") is not None else "width"
