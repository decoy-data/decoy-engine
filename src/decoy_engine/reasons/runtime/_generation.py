"""Catalog of the ``runtime`` namespace: generation codes that need their own text."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["GENERATION_VALUE_TYPE_MISMATCH"]

_d = _catalog.runtime("ExecutionError")

GENERATION_VALUE_TYPE_MISMATCH = _d(
    "generation_value_type_mismatch",
    "A generated column holds values that do not share one Arrow type, and the column declares no "
    "output type.",
    since=UNRELEASED,
)
