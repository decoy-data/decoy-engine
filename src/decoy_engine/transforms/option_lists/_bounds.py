"""The `bounds` of a `derived` column: one parse, and the reason of a value it cannot read."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    option_row,
)
from decoy_engine.internal.exact_values import (
    BoundSyntaxError,
    bounds_inverted,
    parse_bound,
)

__all__ = ["DERIVED_BOUNDS_KEYS", "bounds_problem", "parse_bounds"]

# The `bounds` option of `derived` is a mapping of its own. A bound may be the text of a number, so
# that it stays exact.
DERIVED_BOUNDS_KEYS: OptionRow = option_row(
    SafeText.const("The bounds option of the derived strategy"),
    *(
        OptionSpec(
            name,
            (OptionType.WHOLE_NUMBER, OptionType.NUMBER, OptionType.TEXT),
            null=NullMeans.NOT_SET,
            owner="decoy_engine.internal.exact_values:parse_bound",
        )
        for name in (SafeText.const("min"), SafeText.const("max"))
    ),
)


def parse_bounds(bounds: Mapping[str, Any]) -> dict[str, int | float | Decimal]:
    """The exact `min` and `max` that are set. A null side is no bound.

    Raises:
        BoundSyntaxError: a side is not a number. Fixed text, nothing chained.
    """
    given = {side: bounds.get(side) for side in DERIVED_BOUNDS_KEYS.keys}
    return {side: parse_bound(value) for side, value in given.items() if value is not None}


def bounds_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of `bounds` that a run cannot cut at, or None.

    `parse_bound` reads a boolean as 1 or 0; a config that writes one means something else."""
    bounds: Mapping[str, Any] = cfg["bounds"]
    if any(
        side not in DERIVED_BOUNDS_KEYS.keys or isinstance(value, bool)
        for side, value in bounds.items()
    ):
        return reasons.plan.DERIVED_BOUNDS_INVALID
    try:
        parsed = parse_bounds(bounds)
    except BoundSyntaxError:
        return reasons.plan.DERIVED_BOUNDS_INVALID
    inverted = bounds_inverted(parsed.get("min"), parsed.get("max"))
    return reasons.plan.DERIVED_BOUNDS_INVERTED if inverted else None
