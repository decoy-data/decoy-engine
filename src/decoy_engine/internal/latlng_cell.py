"""Reading one `lat,lng` cell."""

from __future__ import annotations

import math


def parse_latlng(value: str) -> tuple[float, float] | None:
    """Parse a 'lat,lng' string into (lat, lng) floats; None for anything else, `nan` and `inf`
    included: H3 raises on a coordinate that is not finite."""
    try:
        parts = value.strip().split(",", 1)
        if len(parts) != 2:
            return None
        lat, lng = float(parts[0].strip()), float(parts[1].strip())
        return (lat, lng) if math.isfinite(lat) and math.isfinite(lng) else None
    except (ValueError, AttributeError):
        return None
