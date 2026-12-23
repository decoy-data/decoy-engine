"""Catalog of the ``runtime`` namespace: validator date-binding codes."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["VALIDATOR_DATE_BINDING_UNDECLARED"]

_d = _catalog.runtime("ValidatorStateError")

VALIDATOR_DATE_BINDING_UNDECLARED = _d(
    "validator_date_binding_undeclared",
    "A validator date field is text or a number with no declared layout or unit, or has no date type.",
    since=UNRELEASED,
)
