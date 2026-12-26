"""What one delivery is asked to do and how it ended: the decision, the receipt and the tables that
map every bind outcome and pointer result to a delivery state.

`_stage.py` runs the delivery and looks its results up here. Pattern: one literal row per enum value,
so a new outcome with no row fails at the lookup. Contract: `docs/publication.md`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from decoy_engine import reasons
from decoy_engine.publication._current import PointerResult
from decoy_engine.publication._types import Outcome
from decoy_engine.reasons import ReasonCode

__all__ = [
    "BIND_VERDICTS",
    "SWAP_VERDICTS",
    "DeliveryReceipt",
    "StageDecision",
    "Verdict",
    "combine",
]

DeliveryState = Literal["delivered", "uncertain", "nothing"]

_FAILED = reasons.decoy.PUBLICATION_FAILED
_UNCERTAIN = reasons.decoy.PUBLICATION_COMMIT_UNCERTAIN
_MOVED = reasons.decoy.DELIVERY_POINTER_MOVED


@dataclass(frozen=True)
class DeliveryReceipt:
    """What `deliver` did. `uncertain` counts as delivered: the pointer moved, durability is
    unknown. `cause` is the reason code behind `uncertain` and `nothing`. `superseded` is only for a
    stage opened with `names_later`: the run is in its folder and the pointer names a later run."""

    state: DeliveryState
    cause: ReasonCode | None = None
    superseded: bool = False


@dataclass(frozen=True)
class StageDecision:
    """The delivery decision as plain data: whether to deliver, and which tables go out."""

    deliver: bool
    delivered: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if type(self.deliver) is not bool:
            raise ValueError("invalid deliver")
        if type(self.delivered) is not frozenset or not all(type(t) is str for t in self.delivered):
            raise ValueError("invalid delivered")


@dataclass(frozen=True)
class Verdict:
    state: DeliveryState
    cause: ReasonCode | None  # None on a refused bind: F22's own code, from the receipt


# The outcome tables (plan 4.4): one row per `Outcome` and per `PointerResult`. A value with no
# row is a KeyError at the lookup, never a silent state; the unit tests walk `get_args` of both.
BIND_VERDICTS: Final[Mapping[Outcome, Verdict]] = {
    "published": Verdict("delivered", None),
    "already_committed": Verdict("delivered", None),
    "commit_uncertain": Verdict("uncertain", _UNCERTAIN),
    "refused": Verdict("nothing", None),
    "operation_conflict": Verdict("nothing", reasons.decoy.PUBLICATION_OPERATION_CONFLICT),
    "failed": Verdict("nothing", _FAILED),
}
SWAP_VERDICTS: Final[Mapping[PointerResult, Verdict]] = {
    "replaced": Verdict("delivered", None),
    "stale": Verdict("nothing", _MOVED),
    "uncertain": Verdict("uncertain", _UNCERTAIN),
    "unknown": Verdict("uncertain", _UNCERTAIN),  # a lost answer: visible or not, unknown
    "failed": Verdict("nothing", _FAILED),
    "conflict": Verdict("nothing", _FAILED),
}


def combine(bind: Verdict, swap: Verdict) -> DeliveryReceipt:
    if swap.state == "nothing":
        return DeliveryReceipt("nothing", swap.cause)
    if "uncertain" in (bind.state, swap.state):
        return DeliveryReceipt("uncertain", _UNCERTAIN)
    return DeliveryReceipt("delivered")
