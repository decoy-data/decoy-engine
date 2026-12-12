"""Behavior versions: the one list of versions and the one resolver for the key."""

from __future__ import annotations

from decoy_engine.behavior._registry import (
    DEFAULT_VERSION,
    MISSING,
    NEWEST_VERSION,
    VERSIONS,
    admit,
    is_listed,
    resolve,
    without_default,
)

__all__ = [
    "DEFAULT_VERSION",
    "MISSING",
    "NEWEST_VERSION",
    "VERSIONS",
    "admit",
    "is_listed",
    "resolve",
    "without_default",
]
