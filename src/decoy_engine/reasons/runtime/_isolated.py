"""Catalog of the ``runtime`` namespace: what the isolated worker's caller is refused."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Outcome, Phase, RetryClass

__all__ = ["ISOLATED_MEMORY_CAP_UNSUPPORTED"]

_d = _catalog.runtime("ExecutionError")

ISOLATED_MEMORY_CAP_UNSUPPORTED = _d(
    "isolated_memory_cap_unsupported",
    "A hard memory cap on the isolated worker needs Linux; run without the cap.",
    phases=(Phase.RESOLVE,),
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since=UNRELEASED,
)
