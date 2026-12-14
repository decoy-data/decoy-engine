"""Catalog of the ``safe_output`` namespace: tombstones of identities that shipped and were renamed.

A reason that shipped in a tagged release stays resolvable by its historic name so persisted
log lines can still be read: it is deprecated, never deleted, and points at its replacement.
"""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["LEGACY_WITHHELD"]

# Renamed: "legacy" said nothing about why the line was withheld. The new code says the text was
# not checked. Same owner, summary and `since` as when it shipped.
LEGACY_WITHHELD = _catalog.safe_output("SafeOutput")(
    "legacy_withheld",
    "Older log lines were withheld because they may contain unchecked text.",
    since="1.5.0",
    deprecated_in=UNRELEASED,
    replaced_by=("safe_output", "unchecked_withheld"),
)
