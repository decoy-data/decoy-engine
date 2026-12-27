"""Catalog of the ``runtime`` namespace: the ``letter_case`` option of a masked faker column."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["LETTER_CASE_REQUIRES_TEXT"]

_d = _catalog.runtime("GenerationError")

LETTER_CASE_REQUIRES_TEXT = _d(
    "letter_case_requires_text",
    "A provider of a column with letter_case returned a value that is not text.",
    since=UNRELEASED,
)
