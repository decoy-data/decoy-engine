"""A starter note says when the output may no longer fit the column's type, length or unique rule.

All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling._starter_config import StarterConfig
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteKind, column_fit
from decoy_engine.validation.starter_review import ReviewDecision, ReviewVerdict, apply_review

ROWS = 200
CANARY = "CANARY-fit-7d2a"


def _scan(root: Path, tables: dict[str, dict[str, list[Any]]]) -> Any:
    sources = {}
    for name, columns in tables.items():
        path = root / f"{name}.csv"
        pd.DataFrame(columns).to_csv(path, index=False)
        sources[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    return scan_sources(sources)


def _build(root: Path, columns: dict[str, list[Any]]) -> StarterConfig:
    return starter_config(_scan(root, {"t": columns}))


PATIENTS: dict[str, list[Any]] = {
    "salary": [130000 + 351 * i for i in range(ROWS)],
    "amount": [round(10 + 1.25 * i, 2) for i in range(ROWS)],
    "state": [("OH", "TX", "NY")[i % 3] for i in range(ROWS)],
    "active": [i % 2 == 0 for i in range(ROWS)],
    "email": [f"user{i}@example.com" for i in range(ROWS)],
    "zip": [f"{10000 + i:05d}" for i in range(ROWS)],
    "visit_date": [f"2020-{1 + i % 12:02d}-{1 + i % 28:02d}" for i in range(ROWS)],
}

EXPECTED = {
    "salary": (
        "unique whole numbers, likely a key; number becomes text, 64 characters",
        "After masking, this column holds text of 64 characters. It held numbers before.",
    ),
    "amount": (
        "no PII found, safe default; number becomes text, every value is REDACTED",
        "After masking, this column holds the text REDACTED in every value. "
        "It held numbers before.",
    ),
    "state": (
        "no PII found, safe default; every value is REDACTED",
        "After masking, every value in this column is REDACTED.",
    ),
    "active": (
        "no PII found, safe default; true/false becomes text, every value is REDACTED",
        "After masking, this column holds the text REDACTED in every value. "
        "It held true/false values before.",
    ),
    "email": (
        "found email; length can change, values can repeat",
        "After masking, the length of a value can change. Two different values can become the same.",
    ),
    "zip": (
        "found us_zip; a cell can come out empty; values can repeat",
        "After masking, a value in this column has at most 3 characters. "
        "Two different values can become the same.",
    ),
}


@pytest.fixture(scope="module")
def patients(tmp_path_factory: pytest.TempPathFactory) -> StarterConfig:
    return _build(tmp_path_factory.mktemp("patients"), PATIENTS)


@pytest.mark.parametrize("column", sorted(EXPECTED))
def test_a_column_that_no_longer_fits_says_how(patients: StarterConfig, column: str) -> None:
    short, sentence = EXPECTED[column]
    note = patients.reasons[("t", column)]
    assert note.short == short
    assert note.kinds[-1] is NoteKind.SCHEMA_FIT
    assert patients.notes[("t", column)].endswith(f" {sentence}")


def test_a_shifted_date_that_still_fits_has_no_schema_part(patients: StarterConfig) -> None:
    note = patients.reasons[("t", "visit_date")]
    assert NoteKind.SCHEMA_FIT not in note.kinds
    assert "After masking" not in patients.notes[("t", "visit_date")]


def test_the_legend_explains_the_part_and_states_the_join_fact() -> None:
    assert NOTE_LEGEND[NoteKind.SCHEMA_FIT] == (
        "becomes X, X characters, can repeat: the output may not fit the old type, length or "
        "unique rule."
    )
    assert NOTE_LEGEND[NoteKind.INTEGER_KEY] == (
        "unique whole numbers, likely a key: a join needs hash, one namespace and the same "
        "stored type."
    )


def test_a_shorter_value_keeps_the_cut_length_a_limit(tmp_path: Path) -> None:
    zips = [f"{10000 + i:05d}" for i in range(ROWS - 1)] + ["42"]
    result = _build(tmp_path, {"zip": zips})
    assert result.notes[("t", "zip")].endswith(
        " After masking, a value in this column has at most 3 characters. "
        "Two different values can become the same."
    )


def test_a_column_with_no_value_claims_no_old_type(tmp_path: Path) -> None:
    result = _build(tmp_path, {"memo": [None] * ROWS, "n": list(range(ROWS))})
    slot = ("t", "memo")
    assert result.reasons[slot].short == "no PII found, safe default; every value is REDACTED"
    assert result.notes[slot].endswith(" After masking, every value in this column is REDACTED.")


def test_no_value_of_the_data_is_in_a_note_or_the_legend(tmp_path: Path) -> None:
    columns = {
        "memo": [f"{CANARY}-{i}" for i in range(ROWS)],
        "email": [f"{CANARY}{i}@example.com" for i in range(ROWS)],
        "zip": [f"{CANARY}{i}" for i in range(ROWS)],
        "user_id": [f"{CANARY}-{i}" for i in range(ROWS)],
    }
    result = _build(tmp_path, columns)
    text = [*result.notes.values(), *(r.short for r in result.reasons.values())]
    text += NOTE_LEGEND.values()
    assert CANARY not in " ".join(text)


def test_a_repeat_after_the_scanned_rows_is_covered_by_can(tmp_path: Path) -> None:
    emails = [f"user{i}@example.com" for i in range(10_000)]
    emails += ["user0@example.com", "a.far.longer.address.than.any.before@example.com"]
    result = _build(tmp_path, {"email": emails})
    assert result.reasons[("t", "email")].short == (
        "found email; length can change, values can repeat"
    )


@pytest.mark.parametrize(
    ("entry", "over"),
    [
        ({"strategy": "hash"}, {"min_length": 64, "max_length": 64}),
        ({"strategy": "truncate", "provider_config": {"length": 3}}, {"max_length": 3}),
        ({"strategy": "fpe"}, {"is_likely_unique": True}),
        ({"strategy": "date_shift"}, {"inferred_type": "date", "is_likely_unique": True}),
        ({"strategy": "passthrough"}, {}),
    ],
)
def test_a_rule_that_keeps_the_column_as_it_was_adds_nothing(
    entry: dict[str, Any], over: dict[str, Any]
) -> None:
    stats = {"inferred_type": "string", "is_likely_unique": False, **over}
    assert column_fit(entry, type("Stats", (), stats)()) is None


def test_a_review_that_dissolves_a_shared_key_keeps_the_schema_part(tmp_path: Path) -> None:
    ids = [f"C{i:03d}" for i in range(30)]
    built = starter_config(
        _scan(
            tmp_path,
            {"a": {"customer_id": ids}, "b": {"customer_id": ids * 2, "note": ["x"] * 60}},
        )
    )
    slot = ("a", "customer_id")
    assert built.reasons[slot].short == "shared key with b.customer_id; 64 characters"
    result = apply_review(built, [ReviewDecision("b", "customer_id", ReviewVerdict.DROP)])
    assert result.reasons[slot].short == "check suggested rule; 64 characters"
    assert result.notes[slot].endswith("every value in this column has 64 characters.")
    assert result.reasons.keys() == result.notes.keys()
