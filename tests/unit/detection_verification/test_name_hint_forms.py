"""A column name gives the same hint however it is spelled: snake, kebab, dot, camel or Pascal.

All values are made up.
"""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import pytest

from decoy_engine import scan_set_to_dict, scan_sources
from decoy_engine.detection.detectors import (
    detect_mrn,
    hits_custom_name_hint,
    hits_name_hint,
    name_hint_extras,
    run_all_detectors,
)
from decoy_engine.detection.name_hints.loader import load_name_hint_terms, name_readings
from decoy_engine.detection.types import CustomDetectorSpec
from decoy_engine.verification import check_unmasked_columns
from decoy_engine.verification.postmask.residual_pii import check_residual_pii


def _forms(snake: str) -> dict[str, str]:
    words = snake.split("_")
    pascal = "".join(w[:1].upper() + w[1:] for w in words)
    return {
        "snake": snake,
        "kebab": "-".join(words),
        "dot": ".".join(words),
        "camel": words[0] + pascal[len(words[0]) :],
        "pascal": pascal,
        "space": " ".join(words),
    }


@pytest.mark.parametrize("detector_id", sorted(load_name_hint_terms()))
def test_every_shipped_term_hits_in_every_form(detector_id: str) -> None:
    missed = [
        (form, name)
        for term in load_name_hint_terms()[detector_id]
        for around in (term, f"old_{term}", f"{term}_text")
        for form, name in _forms(around).items()
        if not hits_name_hint(detector_id, name)
    ]
    assert missed == []


@pytest.mark.parametrize(
    ("name", "readings"),
    [
        ("patient_id", ("patient_id",)),
        ("customerID", ("customerID", "customer_ID")),
        ("IPAddress", ("IPAddress", "IP_Address")),
        ("IPv4Address", ("IPv4Address", "IPv4_Address", "I_Pv4_Address")),
        ("SSNId", ("SSNId", "SSN_Id")),
        ("PatientIDs", ("PatientIDs", "Patient_IDs", "Patient_I_Ds")),
        ("account-NUmber", ("account-NUmber", "account_NUmber", "account_N_Umber")),
        ("caféName", ("caféName", "café_Name")),
        ("ÉTATCivil", ("ÉTATCivil", "ÉTAT_Civil")),
        ("First Name", ("First_Name",)),
        ("my dOB", ("my_dOB", "my_d_OB")),
        ("", ("",)),
    ],
)
def test_a_name_is_read_as_written_and_with_its_words_apart(
    name: str, readings: tuple[str, ...]
) -> None:
    assert name_readings(name) == readings


@pytest.mark.parametrize(
    ("name", "detector_id"),
    [
        *(("IPAddress", "ipv4"), ("IPv4Address", "ipv4"), ("SSNLast4", "ssn"), ("SSNId", "ssn")),
        *(("PANNumber", "pan"), ("PANNo", "pan"), ("caféName", "person_name")),
        # Only the name as written holds these: the split cuts the term.
        *(("dOB", "iso_date"), ("iBAN", "iban"), ("my dOB", "iso_date")),
    ],
)
def test_one_reading_with_the_term_is_enough(name: str, detector_id: str) -> None:
    assert hits_name_hint(detector_id, name)


def test_letter_codes_stay_found_under_an_odd_capital() -> None:
    assert detect_mrn(pd.Series(_CODES * 10), "account-NUmber") is not None


@pytest.mark.parametrize("name", ["dOB_suffix\nmore", "more\ndOB_suffix", "x\ndob\ny", "dob\n"])
def test_a_line_break_in_a_header_does_not_matter(name: str) -> None:
    spec = CustomDetectorSpec(id="custom__dob", pattern=".+", name_hints=["dob"])
    assert hits_name_hint("iso_date", name)
    assert hits_custom_name_hint(spec, name)


@pytest.mark.serial
def test_the_search_time_grows_straight_with_the_name() -> None:
    # A pattern that rereads the rest of the name at each term needs seconds here.
    name = "ward_code_" * 8000 + "\n!"
    with name_hint_extras({"mrn": ["WardCode_x"], "npi": ["WardCode"]}):
        start = time.perf_counter()
        assert not hits_name_hint("mrn", name)
        assert hits_name_hint("npi", name)
        assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize(
    "name",
    [
        *("userID", "rowGUID", "Company", "Micro", "PatientIDs", "URLs", "Phonetic", "Shipment"),
        *("Discard", "Description", "StartedAt", "OAuth2Token", "Zipper", "Datetime", "", "ID"),
    ],
)
def test_names_without_a_term_stay_without_a_hint(name: str) -> None:
    assert [d for d in load_name_hint_terms() if hits_name_hint(d, name)] == []


_WORDS = ["Lantern", "Harbor", "Meadow"]
_PEOPLE = ["Ada Quill", "Tomas Reed", "Ines Falk"]
_CODES = ["KLMXQ", "BTRWA", "ZOPEN"]

# (name, the same name in snake case, values, detectors that match)
NAMES: list[tuple[str, str, list[str], set[str]]] = [
    ("customerID", "customer_id", _CODES, {"mrn"}),
    ("CustomerID", "customer_id", ["41001", "41002"], {"mrn", "us_zip"}),
    ("AccountNumber", "account_number", ["QX00000041", "QX00000042"], {"mrn"}),
    ("AccountStatus", "account_status", ["active", "lapsed"], set()),
    ("ChartType", "chart_type", ["inpatient", "outpatient"], set()),
    ("AddressLine1", "address_line1", ["12 Fern Road", "9 Mill Lane"], {"address"}),
    ("postalCode", "postal_code", ["12345", "QX1 4ZZ"], {"us_zip"}),
    ("homePhone", "home_phone", ["(212) 555-0101", "(212) 555-0102"], {"us_phone"}),
    ("FirstName", "first_name", ["Ada", "Tomas"], {"first_name", "person_name"}),
    ("lastName", "last_name", ["Quill", "Reed"], {"last_name", "person_name"}),
    ("MiddleName", "middle_name", ["Jo", "Lee"], {"person_name"}),
    ("contactName", "contact_name", _PEOPLE, {"person_name"}),
    ("photoPath", "photo_path", ["pics/a1.bmp", "pics/a2.bmp"], {"biometric_id"}),
    # Broad terms: `name` and `photo` hint here in snake case too.
    ("ProductName", "product_name", _WORDS, {"person_name"}),
    ("categoryName", "category_name", _WORDS, {"person_name"}),
    ("FileName", "file_name", _WORDS, {"person_name"}),
    ("GroupName", "group_name", _WORDS, {"person_name"}),
    ("companyName", "company_name", _WORDS, {"person_name"}),
    ("shipName", "ship_name", _WORDS, {"person_name"}),
    ("ProductPhotoID", "product_photo_id", ["1", "2"], {"biometric_id"}),
    ("LargePhoto", "large_photo", ["4749", "4750"], {"biometric_id"}),
]


@pytest.mark.parametrize(("name", "snake", "values", "found"), NAMES, ids=[n[0] for n in NAMES])
def test_a_camel_case_column_is_found_like_its_snake_case_twin(
    name: str, snake: str, values: list[str], found: set[str]
) -> None:
    series = pd.Series(values * 10)
    matches = run_all_detectors(series, name)
    assert {m.detector_id for m in matches} == found
    assert matches == run_all_detectors(series, snake)


@pytest.mark.parametrize("term", ["ward_code", "ward-code", "WardCode"])
@pytest.mark.parametrize("column", list(_forms("ward_code").values()))
def test_a_caller_term_hits_in_every_form(term: str, column: str) -> None:
    codes = pd.Series(_CODES * 10)
    assert detect_mrn(codes, column) is None
    with name_hint_extras({"mrn": [term]}):
        assert detect_mrn(codes, column) is not None
    spec = CustomDetectorSpec(id="custom__ward", pattern="[A-Z]+", name_hints=[term])
    assert hits_custom_name_hint(spec, column)
    assert not hits_custom_name_hint(spec, "WardCodes")


def test_scan_to_checks_name_a_kept_camel_case_identifier(tmp_path: Path) -> None:
    frame = pd.DataFrame({"PatientId": _CODES * 10, "Company": _WORDS * 10})
    path = tmp_path / "visits.csv"
    frame.to_csv(path, index=False)
    scan = scan_sources(
        {"visits": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}
    )
    columns = [{"name": name, "strategy": "passthrough"} for name in frame.columns]
    config = {"version": 2, "tables": [{"name": "visits", "columns": columns}]}
    verdict = check_unmasked_columns(config, scan_set_to_dict(scan, detail=False))
    assert [f.column for f in verdict.findings] == ["PatientId"]
    left = check_residual_pii({"visits": frame}, config, source_frames={"visits": frame})
    assert {f.column for f in left} == {"PatientId"}
