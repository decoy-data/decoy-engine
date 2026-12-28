"""What a detector match identifies, and the one way a built-in detector is registered.

Each built-in detector states its class in its `@built_in_detector(...)` line, and that line is
also what registers it, so a detector cannot run in a scan without a class. The PII score of a
column reads the class. `mrn` is `QUASI` because its name hints also claim plain account, customer
and employee ids. `icd10` is `NONE`: a diagnosis names no one, and plain keys such as `C001` have the
form of a code. A `NONE` match is still reported; it adds no score.

A medical record number has no format or check digit of its own, so only the words around a value
say what it is. Source pattern: the context words of Microsoft Presidio's pattern recognizers
(`LemmaContextAwareEnhancer`). For a column the context is its name, so `shown_detector_id` calls
an `mrn` match an identifier when the name speaks of an account, customer, client, employee or
member and of no patient record. The detector id, the match and the rule stay those of `mrn`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from enum import Enum
from typing import Any, TypeVar

from decoy_engine.detection.name_hints.loader import name_readings

_Detector = TypeVar("_Detector", bound=Callable[..., Any])


class IdentifierClass(str, Enum):
    DIRECT = "direct"  # the value alone points to one person, account or device
    QUASI = "quasi"  # narrows down a person only together with other columns
    NONE = "none"  # says nothing about who a row is about


def _words(terms: str) -> re.Pattern[str]:
    """Any of `terms` as whole words of a column name, delimited as name hints are."""
    return re.compile(rf"(?i)(?<![^._-])(?:{terms})(?![^._-])")


# Both lists split the `mrn` name hints; a name that holds a word of each is a medical record.
_GENERAL_ID = _words("acct|account|cust_id|customer_id|client_id|emp_id|employee_id|member_num")
_MEDICAL_RECORD = _words(
    "mrn|medical_record|chart|chart_num|chart_number|medical_id|med_rec|patient_id|pt_id|pat_id"
)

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


def shown_detector_id(detector_id: str, column_name: str) -> str:
    """The word a note uses for a match of `detector_id` on the column `column_name`."""
    readings = name_readings(column_name)
    general, medical = (any(map(p.search, readings)) for p in (_GENERAL_ID, _MEDICAL_RECORD))
    return "identifier" if detector_id == "mrn" and general and not medical else detector_id
