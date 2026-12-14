"""Catalog of the ``route`` namespace: tombstones of identities that shipped and were renamed.

A reason that shipped in a tagged release stays resolvable by its historic name so persisted
evidence can still be read: it is deprecated, never deleted, and points at its replacement.
"""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "LEGACY_LANE",
    "POST_SCAN_INTEGRITY_REQUESTED",
    "STREAMING_DISABLED",
    "VALIDATORS_PRESENT",
    "WHEN_READS_MASKED_COLUMN",
]

# Regex-only integrity no longer keeps a run resident; only a model ask does.
POST_SCAN_INTEGRITY_REQUESTED = _catalog.route("decoy_engine.execution._pipeline_routing")(
    "post_scan_integrity_requested",
    "The Post-scan integrity checks need the full frame resident.",
    deprecated_in="1.27.0",
    replaced_by=("route", "post_scan_models_resident"),
)

# A validators block no longer changes the route: the job takes the route it takes without it.
VALIDATORS_PRESENT = _catalog.route("decoy_engine.execution.physical._reasons")(
    "validators_present",
    "Validators present.",
    deprecated_in="1.36.0",
    replaced_by=("route", "validators_need_transactional_sink"),
)

# A `when:` now reads original values on every route, so no table declines for reading a column an
# earlier node masks (WHEN-READS-SOURCE). Retired with no successor: nothing replaces the decline.
WHEN_READS_MASKED_COLUMN = _catalog.route("RouteDeclineCode")(
    "when_reads_masked_column",
    "When reads masked column.",
    deprecated_in="1.36.0",
)

# `run_pipeline` lost its stream switch, so no run is resident for that reason.
# Retired with no successor: a caller who wants resident outputs passes no sink.
STREAMING_DISABLED = _catalog.route("decoy_engine.execution._chunked_output_sink")(
    "streaming_disabled",
    "Streamed chunked output is disabled for this run.",
    deprecated_in="1.37.0",
)

# Renamed: the old name read as a lane that no longer exists. The code now says which switch
# keeps the output resident. Same owner and summary as when it shipped.
LEGACY_LANE = _catalog.route("decoy_engine.execution._chunked_output_sink")(
    "legacy_lane",
    "The legacy chunked lane keeps its output resident.",
    deprecated_in=UNRELEASED,
    replaced_by=("route", "dispatcher_off"),
)
