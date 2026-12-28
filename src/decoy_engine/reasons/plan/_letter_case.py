"""Catalog of the ``plan`` namespace: the ``letter_case`` option of a faker column."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Phase

__all__ = [
    "LETTER_CASE_INVALID",
    "LETTER_CASE_RELATIONSHIP_DIFFERS",
    "LETTER_CASE_UNSUPPORTED",
]

_d = _catalog.plan("PlanCompileError")
# A pipeline config is checked at validation time and again when the plan compiles.
_BOTH = (Phase.CONFIGURATION, Phase.COMPILE)

LETTER_CASE_INVALID = _d(
    "letter_case_invalid",
    "letter_case is one of `upper`, `lower`, `title` and `sentence`.",
    phases=_BOTH,
    since=UNRELEASED,
)
LETTER_CASE_RELATIONSHIP_DIFFERS = _d(
    "letter_case_relationship_differs",
    "A child key column names a letter_case that is not its parent key's.",
    phases=_BOTH,
    since=UNRELEASED,
)
LETTER_CASE_UNSUPPORTED = _d(
    "letter_case_unsupported",
    "This strategy, provider, generator or coherent group does not take letter_case.",
    phases=_BOTH,
    since=UNRELEASED,
)
