"""The starter note of an account, customer or employee id does not call it a medical record."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.detection._identifier_class import shown_detector_id
from decoy_engine.detection.name_hints.loader import load_name_hint_terms
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling.starter._notes import _evidence

GENERAL = [
    "account_nbr",
    "acct_no",
    "account_number",
    "ACCT",
    "cust_id",
    "customer_id",
    "client_id",
    "emp_id",
    "employee_id",
    "member_num",
    "patient_account_no",
]
MEDICAL = [
    "mrn",
    "medical_record_number",
    "patient_mrn",
    "chart_no",
    "patient_id",
    "pt_id",
    "pat_id",
    "med_rec",
    "medical_id",
    "mrn_account",
    "account.chart_number",
]


def _starter(tmp_path: Path, columns: list[str], values: list[str]) -> Any:
    source = tmp_path / "t.csv"
    rows = "".join(",".join([v] * len(columns)) + "\n" for v in values)
    source.write_text(",".join(columns) + "\n" + rows, encoding="utf-8")
    spec = {"type": "file", "format": "csv", "path": str(source), "has_header": True}
    return starter_config(scan_sources({"t": spec}))


def _by_column(starter: Any) -> dict[str, Any]:
    return {s.column: s for s in starter.suggestions}


@pytest.mark.parametrize(
    "values",
    [
        [str(10_000_000 + 37 * i) for i in range(30)],
        [f"ACC{100000 + i}" for i in range(30)],
    ],
    ids=["digits", "prefixed"],
)
def test_a_general_id_is_hashed_and_noted_as_an_identifier(
    tmp_path: Path, values: list[str]
) -> None:
    starter = _starter(tmp_path, GENERAL, values)
    for column, suggestion in _by_column(starter).items():
        note = starter.notes[("t", column)]
        assert (suggestion.strategy, suggestion.detector_id) == ("hash", "mrn"), column
        assert starter.reasons[("t", column)].parts[0].text == "found identifier", column
        assert "identifier numbers" in note, column
        assert "medical" not in note.lower() and "mrn" not in note.lower(), column


def test_a_medical_record_column_keeps_its_note(tmp_path: Path) -> None:
    starter = _starter(tmp_path, MEDICAL, [f"MRN{100000 + i}" for i in range(30)])
    for column, suggestion in _by_column(starter).items():
        assert (suggestion.strategy, suggestion.detector_id) == ("hash", "mrn"), column
        assert starter.reasons[("t", column)].parts[0].text == "found mrn", column
        assert "medical record numbers" in starter.notes[("t", column)], column


def test_a_general_id_stored_as_decimals_is_noted_as_an_identifier(tmp_path: Path) -> None:
    source = tmp_path / "t.parquet"
    pq.write_table(pa.table({"acct_no": [1234567.0 + i for i in range(30)]}), source)
    spec = {"type": "file", "format": "parquet", "path": str(source)}
    starter = starter_config(scan_sources({"t": spec}))
    assert _by_column(starter)["acct_no"].strategy == "redact"
    assert starter.reasons[("t", "acct_no")].parts[0].text == (
        "found identifier, stored as decimal numbers"
    )
    assert "mrn" not in starter.notes[("t", "acct_no")]


def test_a_second_signal_is_listed_beside_the_identifier(tmp_path: Path) -> None:
    starter = _starter(tmp_path, ["acct"], [f"{10000 + 17 * i:05d}" for i in range(30)])
    short = starter.reasons[("t", "acct")].short
    assert "identifier" in short and "mrn" not in short
    assert "mrn" not in starter.notes[("t", "acct")]


def test_other_detector_ids_are_shown_as_they_are() -> None:
    assert shown_detector_id("pan", "account_number") == "pan"
    assert shown_detector_id("mrn", "col3") == "mrn"
    for name in ("AccountNumber", "customerID", "Client Id", "MEMBER-NUM"):
        assert shown_detector_id("mrn", name) == "identifier"
    for name in ("PatientId", "PatientAccountMRN", "medicalId"):
        assert shown_detector_id("mrn", name) == "mrn"


def test_every_mrn_name_hint_is_shown_as_one_kind() -> None:
    general = {t for t in load_name_hint_terms()["mrn"] if shown_detector_id("mrn", t) != "mrn"}
    assert general == {
        "cust_id",
        "customer_id",
        "client_id",
        "emp_id",
        "employee_id",
        "member_num",
        "acct",
        "account",
        "acct_id",
        "acct_no",
        "acct_num",
        "acct_nbr",
        "acct_number",
        "account_id",
        "account_no",
        "account_num",
        "account_nbr",
        "account_number",
    }


def test_model_evidence_names_the_regex_match_the_same_way() -> None:
    match = SimpleNamespace(detector_id="mrn", match_rate=1.0)
    stats = SimpleNamespace(name="acct_no", detector_matches=[match])
    model = SimpleNamespace(id="pack", version="1")
    hit = SimpleNamespace(detector_id="pan", source="classifier", band="review", model=model)
    assert _evidence(stats, [hit]).endswith("regex says identifier; regex kept")
