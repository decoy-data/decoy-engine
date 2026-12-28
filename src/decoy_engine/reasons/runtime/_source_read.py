"""Catalog of the ``runtime`` namespace: a source that cannot be read as its declared format."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["SOURCE_DECODE_FAILED"]

_d = _catalog.runtime("ExecutionError")

SOURCE_DECODE_FAILED = _d(
    "source_decode_failed",
    "A source could not be decoded: it holds bytes that are not text, or a damaged stream.",
    since=UNRELEASED,
)
