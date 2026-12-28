"""Reason codes of the types in a table's transforms."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["EXPRESSION_LITERAL_TYPE_MISMATCH"]

_d = _catalog.runtime("TransformError")

# The run-time side of the plan check of the same name, for a type only the values show.
EXPRESSION_LITERAL_TYPE_MISMATCH = _d(
    "expression_literal_type_mismatch",
    "A transform compares or calculates with a column and a value of another type.",
    since=UNRELEASED,
)
