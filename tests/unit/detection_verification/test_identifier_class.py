"""Every built-in detector states what a match of it identifies, and the PII score reads that."""

from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest

from decoy_engine.detection import (
    REGISTERED_DETECTORS,
    IdentifierClass,
    detectors,
    identifier_class_for,
)
from decoy_engine.detection.types import CustomDetectorSpec, DetectorMatch
from decoy_engine.profiling.profiler import _score_pii, profile_columns
from decoy_engine.profiling.scan_set import PII_CANDIDATE_THRESHOLD

# In registry order: the order breaks a match-rate tie, so it is part of the contract.
EXPECTED = {
    "email": "direct",
    "ssn": "direct",
    "us_phone": "direct",
    "us_zip": "quasi",
    "first_name": "direct",
    "last_name": "direct",
    "person_name": "direct",
    "address": "direct",
    "iso_date": "quasi",
    "us_date": "quasi",
    "eu_date": "quasi",
    "pan": "direct",
    "cvv": "direct",
    "iban": "direct",
    "ipv4": "direct",
    "icd10": "none",
    "npi": "direct",
    "mrn": "quasi",
    "url": "quasi",
    "fax_number": "direct",
    "health_plan_id": "direct",
    "license_num": "direct",
    "vehicle_id": "direct",
    "device_id": "direct",
    "biometric_id": "direct",
}


def _registered() -> list[str]:
    return [fn.__name__.removeprefix("detect_") for fn in REGISTERED_DETECTORS]


def unclassed_detectors(source: str) -> list[str]:
    """Every module-level `detect_*` function without an `@built_in_detector(IdentifierClass.X)` line."""
    return [
        node.name
        for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name.startswith("detect_")
        and not any(
            isinstance(d, ast.Call)
            and isinstance(d.func, ast.Name)
            and d.func.id == "built_in_detector"
            and len(d.args) == 1
            and isinstance(d.args[0], ast.Attribute)
            for d in node.decorator_list
        )
    ]


def test_every_detector_states_a_class() -> None:
    assert unclassed_detectors(Path(detectors.__file__).read_text(encoding="utf-8")) == []


def test_a_detector_without_a_class_is_found() -> None:
    bare = "def detect_x(series, col_name):\n    return None\n"
    assert unclassed_detectors(bare) == ["detect_x"]
    assert unclassed_detectors(f"@built_in_detector(IdentifierClass.DIRECT)\n{bare}") == []


def test_the_classes_and_the_registry_order() -> None:
    assert _registered() == list(EXPECTED)
    assert {d: identifier_class_for(d).value for d in _registered()} == EXPECTED


@pytest.mark.parametrize(
    ("rate", "identifies", "score"),
    [
        (1.0, "direct", 1.0),
        (0.4, "direct", 0.76),
        (1.0, "quasi", 0.6),
        (0.9, "quasi", 0.57),
        (1.0, "none", 0.0),
    ],
)
def test_the_score_follows_the_class(rate: float, identifies: str, score: float) -> None:
    for detector_id in (d for d, c in EXPECTED.items() if c == identifies):
        assert _score_pii([DetectorMatch(detector_id, rate)], 0.0) == score, detector_id


def test_a_custom_detector_states_no_class() -> None:
    assert identifier_class_for("custom__badge") is IdentifierClass.NONE
    frame = pd.DataFrame({"badge": ["B-1", "B-2", "B-1", "B-2"]})
    spec = CustomDetectorSpec(id="custom__badge", pattern=r"B-\d")
    (field,) = profile_columns(frame, "t", custom_detectors=[spec]).fields
    assert [m.detector_id for m in field.detector_matches] == ["custom__badge"]
    assert field.pii_score == 0.0


def test_every_direct_match_is_a_pii_candidate() -> None:
    lowest = _score_pii([DetectorMatch("address", 0.4)], 0.0)
    assert lowest >= PII_CANDIDATE_THRESHOLD


def test_a_weaker_match_listed_first_does_not_hide_a_direct_one() -> None:
    # Nine codes with the form of an ICD-10 code: icd10 and device_id both match at 0.9.
    frame = pd.DataFrame({"device_id": ["C001"] * 9 + ["?"]})
    (field,) = profile_columns(frame, "t").fields
    assert [(m.detector_id, m.match_rate) for m in field.detector_matches] == [
        ("icd10", 0.9),
        ("device_id", 0.9),
    ]
    assert field.pii_score == 0.96


def test_an_icd10_match_is_reported_and_does_not_raise_the_flag() -> None:
    frame = pd.DataFrame({"order_key": [f"C{i:03d}" for i in range(1, 21)]})
    (field,) = profile_columns(frame, "t").fields
    assert [(m.detector_id, m.match_rate) for m in field.detector_matches] == [("icd10", 1.0)]
    assert field.pii_score < PII_CANDIDATE_THRESHOLD
