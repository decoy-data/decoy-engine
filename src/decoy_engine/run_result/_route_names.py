"""The one route-name map: the vocabulary of a route as a reader sees it.

``route_summary`` reports a chunked-lane run as ``auto_chunk``, the run record calls it
``chunked``, and the engine's own plan carries the layer-1 route and a separate lane. This leaf
turns any of those spellings into one name, so a label and the run record cannot disagree.
It sits in ``run_result`` because that package is below ``execution`` in the layer contract.
"""

from __future__ import annotations

__all__ = [
    "LANE_CHUNKED",
    "ROUTE_AUTO_CHUNK",
    "ROUTE_NAMES",
    "ROUTE_UNKNOWN",
    "route_name",
]

LANE_CHUNKED = "chunked"
# ``route_summary``'s name for a run whose chunked lane ran; it is an alias of ``chunked``.
ROUTE_AUTO_CHUNK = "auto_chunk"
ROUTE_UNKNOWN = "unknown"

# Every name ``route_name`` can return for a route the engine writes. The run record narrows
# this to its frozen ``ExecutionMode`` enum (``mixed`` reads ``other`` there).
ROUTE_NAMES: frozenset[str] = frozenset(
    {"full_frame", "sequential", "out_of_core", LANE_CHUNKED, "mixed", ROUTE_UNKNOWN}
)


def route_name(route: str, lane: str | None = None) -> str:
    """``chunked`` when the lane is chunked or the route is the auto-chunk alias, else ``route``."""
    if lane == LANE_CHUNKED or route == ROUTE_AUTO_CHUNK:
        return LANE_CHUNKED
    return route
