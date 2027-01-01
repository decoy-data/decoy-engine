"""The refusal of a linked job on proven bytes: no estimate is part of it."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Phase, RetryClass

__all__ = ["FK_INPUT_EXCEEDS_MEMORY"]

_d = _catalog.runtime("ExecutionError")

FK_INPUT_EXCEEDS_MEMORY = _d(
    "fk_input_exceeds_memory",
    "The input of this linked job alone is larger than the memory this machine can give it.",
    phases=(Phase.RESOLVE,),
    retry=RetryClass.ENVIRONMENT_REPAIR,
    since=UNRELEASED,
)
