"""When the ZIP cascade of `geo_generalize` reads nothing but the cell itself."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# A 3-digit area may be written when it has more people than this (45 CFR 164.514(b)(2)(i)(B)).
# It is also the row count that such an area is taken to have, so `zip3` compares the column's own
# count with `k_threshold` only above it.
LARGE_AREA_PEOPLE = 20_000


def reads_own_cell_only(config: Mapping[str, Any]) -> bool:
    """True when no count over the column can change the output of a cell.

    The one place that decides it, for every route that works on a part of the column: the type is
    `zip`, each step before `suppress` is `zip3`, and `k_threshold` is at most `LARGE_AREA_PEOPLE`.
    A config that is not plainly of that form is False, so it stays on the whole-column routes.
    """
    cascade = config.get("cascade")
    threshold = config.get("k_threshold", LARGE_AREA_PEOPLE)
    if config.get("type") != "zip" or not isinstance(cascade, (list, tuple)):
        return False
    if "suppress" not in cascade or type(threshold) is not int:
        return False
    steps = cascade[: cascade.index("suppress")]
    return threshold <= LARGE_AREA_PEOPLE and all(step == "zip3" for step in steps)
