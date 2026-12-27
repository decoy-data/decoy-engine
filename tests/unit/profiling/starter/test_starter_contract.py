"""Every starter choice, run through the real handler, leaves no sensitive cell as it was.

One case per detector descriptor with a starter, on made-up values of the shape the detector
reads.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import detector_entry, recommendations
from decoy_engine.profiling.eval.fixtures import _luhn_check_digit, make_iban, make_npi

STARTERS = tuple(
    d for d in recommendations.DETECTOR_DESCRIPTORS if recommendations.starter_choice(d) is not None
)
# Strategies whose starters are not held to the contract yet, with the reason. `date_shift` can
# draw a shift of 0 days, which leaves that date as it was: remove the entry when issue 68 is fixed.
NOT_YET_HELD = {"date_shift": "issue 68"}
HELD = tuple(d for d in STARTERS if recommendations.starter_choice(d).strategy not in NOT_YET_HELD)
# Enough distinct days that a window holding offset 0 draws it for some of them.
_DAYS = [date(1950, 1, 1) + timedelta(days=i) for i in range(3000)]
_DATE_FORMATS = {"iso_date": "%Y-%m-%d", "us_date": "%m/%d/%Y", "eu_date": "%d.%m.%Y"}
_FIRST = ["James", "Mary", "Robert", "Maria", "John", "Linda"]
_LAST = ["Smith", "Johnson", "Garcia", "Brown", "Miller", "Davis"]
_CITIES = ["Springfield", "Franklin", "Clinton", "Georgetown", "Salem", "Madison"]
_PAN_BODY = "4111111111"


def _pan(i: int) -> str:
    digits = f"{_PAN_BODY}{i:05d}"
    return f"{digits}{_luhn_check_digit(digits)}"


SAMPLES: dict[str, list[str]] = {
    "person_name": [f"{first} {last}" for first in _FIRST for last in _LAST],
    "email": [f"user{i}@example.com" for i in range(50)],
    "us_phone": [f"(415) 555-{100 + i:04d}" for i in range(50)],
    "ssn": [f"123-45-{1000 + i}" for i in range(50)],
    **{name: [d.strftime(fmt) for d in _DAYS] for name, fmt in _DATE_FORMATS.items()},
    "us_zip": [f"{10000 + 17 * i:05d}" for i in range(50)],
    "ipv4": [f"10.1.{i}.{i + 1}" for i in range(50)],
    "mrn": [f"MRN{i:07d}" for i in range(50)],
    "npi": [make_npi(f"1{i:08d}") for i in range(50)],
    "pan": [_pan(i) for i in range(50)],
    "cvv": [f"{100 + i}" for i in range(50)],
    "iban": [make_iban("DE", f"37040044053201{i:04d}") for i in range(50)],
    "icd10": ["I10", "B20", "J45", "Z23", "E11.9", "M79.3", "S72.001A"],
    "uuid": [str(uuid.uuid5(uuid.NAMESPACE_DNS, f"host{i}.example")) for i in range(50)],
    "address_street": [f"{100 + i} Main Street" for i in range(50)],
    "address_city": _CITIES,
    "ndc": [f"0002-{1000 + i}-80" for i in range(50)],
}


def test_every_starter_has_sample_values() -> None:
    assert set(SAMPLES) == set(STARTERS)


@pytest.mark.parametrize("detector_id", HELD)
def test_no_sensitive_cell_stays_as_it_was(detector_id: str, tmp_path: Path) -> None:
    entry = detector_entry(detector_id, "c", date_format=_DATE_FORMATS.get(detector_id))
    assert entry is not None
    values = SAMPLES[detector_id]
    source = tmp_path / "t.csv"
    source.write_text("c\n" + "".join(f"{v}\n" for v in values), encoding="utf-8")
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {},
            "sources": {
                "t": {"type": "file", "format": "csv", "path": str(source), "has_header": True}
            },
            "tables": [{"name": "t", "columns": [entry]}],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
        }
    ).model_dump()
    result = run_pipeline(config, sources={"t": pa.table({"c": values})}, engine_version="test")
    masked = result.outputs["t"].column("c").to_pylist()
    assert len(masked) == len(values)
    unchanged = sum(before == after for before, after in zip(values, masked, strict=True))
    assert unchanged == 0, f"{unchanged} of {len(values)} cells unchanged"


def _review(detector_id: str) -> str:
    choice = recommendations.starter_choice(detector_id)
    assert choice is not None
    return choice.review


def test_diagnosis_codes_are_hashed_and_the_note_names_code_set() -> None:
    assert detector_entry("icd10", "diagnosis") == {
        "name": "diagnosis",
        "strategy": "hash",
        "namespace": "diagnosis",
    }
    assert "code_set: icd10" in _review("icd10")
    assert "Safe Harbor" not in _review("icd10")


def test_the_zip_note_says_the_whole_rule() -> None:
    note = _review("us_zip")
    assert "more than 20,000 people" in note
    assert "000" in note.replace("20,000", "")
