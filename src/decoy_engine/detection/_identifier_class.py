"""What a detector match identifies, and the one way a built-in detector is registered.

Each built-in detector states its class in its `@built_in_detector(...)` line, and that line is
also what registers it, so a detector cannot run in a scan without a class. The PII score of a
column reads the class. `mrn` is `QUASI` because its name hints also claim plain account, customer
and employee ids. `icd10` is `NONE`: a diagnosis names no one, and plain keys such as `C001` have the
form of a code. A `NONE` match is still reported; it adds no score.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import Any, TypeVar

_Detector = TypeVar("_Detector", bound=Callable[..., Any])


class IdentifierClass(str, Enum):
    DIRECT = "direct"  # the value alone points to one person, account or device
    QUASI = "quasi"  # narrows down a person only together with other columns
    NONE = "none"  # says nothing about who a row is about


_BUILT_IN: list[Callable[..., Any]] = []
_CLASS_BY_DETECTOR: dict[str, IdentifierClass] = {}


def built_in_detector(identifies: IdentifierClass) -> Callable[[_Detector], _Detector]:
    """Register a `detect_<id>` function together with what a match of it identifies."""

    def register(fn: _Detector) -> _Detector:
        _CLASS_BY_DETECTOR[fn.__name__.removeprefix("detect_")] = identifies
        _BUILT_IN.append(fn)
        return fn

    return register


def built_in_detectors() -> list[Callable[..., Any]]:
    """The registered detectors in definition order, which breaks a match-rate tie."""
    return list(_BUILT_IN)


def identifier_class_for(detector_id: str) -> IdentifierClass:
    """The class the detector states. A custom detector states none, so it reads as `NONE`."""
    return _CLASS_BY_DETECTOR.get(detector_id, IdentifierClass.NONE)
