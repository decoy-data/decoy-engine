"""Catalog of the ``runtime`` namespace: tombstones of identities that shipped and were removed.

A reason that shipped in a tagged release stays resolvable by its historic name so persisted
evidence can still be read: it is deprecated, never deleted.
"""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = ["OUT_OF_CORE_VALIDATORS_NOT_ADMITTED"]

# The out-of-core route validates every configured check, so it no longer refuses a job for it.
OUT_OF_CORE_VALIDATORS_NOT_ADMITTED = _catalog.runtime("ExecutionError")(
    "out_of_core_validators_not_admitted",
    "Out of core validators not admitted.",
    deprecated_in=UNRELEASED,
    replaced_by=("route", "validators_need_transactional_sink"),
)
