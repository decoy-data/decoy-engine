"""Catalog of the ``runtime`` namespace: the ``rules`` form of a nested column."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["NESTED_RULES_OVERLAP"]

_d = _catalog.runtime("StrategyError")

NESTED_RULES_OVERLAP = _d(
    "nested_rules_overlap",
    "Two rules of one nested column select the same position or an ancestor and its descendant.",
    since=UNRELEASED,
)
