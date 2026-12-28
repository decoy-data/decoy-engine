"""A Parquet column of whole numbers stored as decimals keeps `redact`, with the true reason.

`hash` and `fpe` cannot read a float column, so the detector's own strategy would stop the run.
All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from decoy_engine.profiling import scan_sources
from decoy_engine.profiling._starter_config import StarterConfig, starter_config
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteKind

ROWS = 60
SSNS = [123450000 + 1111 * i for i in range(1, ROWS + 1)]
CASES: dict[str, tuple[str, list[int]]] = {
    "ssn": ("ssn", SSNS),
    "us_phone": ("phone", [2125550100 + i for i in range(ROWS)]),
    "us_zip": ("zip", [10001 + 7 * i for i in range(ROWS)]),
    "mrn": ("mrn", [1234567 + 311 * i for i in range(ROWS)]),
    "iso_date": ("birth_date", [19800101 + i % 28 for i in range(ROWS)]),
}
LONG = (
    "The scan detected {kind}, but the column is stored as decimal numbers, and hash and fpe "
    "cannot read those. redact removes the values. To keep a join, store the column as text or "
    "whole numbers and run decoy init again."
)


def _starter(root: Path, tables: dict[str, dict[str, list[Any]]]) -> StarterConfig:
    sources = {}
    for name, columns in tables.items():
        path = root / f"{name}.parquet"
        frame = pd.DataFrame({c: pd.Series(v, dtype="float64") for c, v in columns.items()})
        frame.to_parquet(path, index=False)
        sources[name] = {"type": "file", "format": "parquet", "path": str(path)}
    return starter_config(scan_sources(sources))


def _entry(result: StarterConfig, column: str) -> dict[str, Any]:
    return next(c for c in result.config["tables"][0]["columns"] if c["name"] == column)


@pytest.mark.parametrize("detector_id", list(CASES))
def test_a_found_kind_keeps_redact_and_says_why(tmp_path: Path, detector_id: str) -> None:
    column, values = CASES[detector_id]
    result = _starter(tmp_path, {"t": {column: [*values, None]}})
    assert _entry(result, column) == {"name": column, "strategy": "redact"}
    short = result.reasons[("t", column)]
    assert short.parts[0].text == f"found {detector_id}, stored as decimal numbers"
    assert short.kinds == (NoteKind.STORED_DECIMAL, NoteKind.SCHEMA_FIT)
    assert result.notes[("t", column)].startswith(LONG.format(kind=detector_id))
    assert [s.decided_by for s in result.suggestions] == ["regex"]
    assert "redact" in NOTE_LEGEND[NoteKind.STORED_DECIMAL]


def test_a_kind_that_is_always_removed_keeps_its_own_note(tmp_path: Path) -> None:
    result = _starter(tmp_path, {"t": {"cvv": [101 + 7 * i for i in range(ROWS)]}})
    assert _entry(result, "cvv") == {"name": "cvv", "strategy": "redact"}
    assert result.reasons[("t", "cvv")].parts[0].text == "found cvv"


def test_a_number_that_matches_nothing_keeps_the_safe_default(tmp_path: Path) -> None:
    prices = [10.25 + i for i in range(ROWS)]
    result = _starter(
        tmp_path, {"t": {"price": prices, "visits": [1.0 + i % 9 for i in range(60)]}}
    )
    for column in ("price", "visits"):
        assert _entry(result, column)["strategy"] == "redact"
        assert result.reasons[("t", column)].parts[0].text == "no PII found, safe default"


def test_a_key_in_two_files_keeps_the_key_warning(tmp_path: Path) -> None:
    ids = [float(v) for v in SSNS]
    result = _starter(tmp_path, {"a": {"person_id": ids}, "b": {"person_id": ids}})
    short = result.reasons[("a", "person_id")]
    assert short.kinds == (NoteKind.NOT_HASHABLE, NoteKind.STORED_DECIMAL, NoteKind.SCHEMA_FIT)
    assert _entry(result, "person_id")["strategy"] == "redact"


def test_the_starter_of_a_decimal_column_compiles(tmp_path: Path) -> None:
    result = _starter(tmp_path, {"t": {c: [*v, None] for c, v in CASES.values()}})
    dumped = PipelineConfig.model_validate(result.config).model_dump()
    profile = profile_source(dumped, seed=1)
    compile_plan(dumped, profile, decoy_engine_version="test", sources=NO_SOURCES)


def test_no_value_is_in_a_note(tmp_path: Path) -> None:
    result = _starter(tmp_path, {"t": {"ssn": [*SSNS, None]}})
    text = result.notes[("t", "ssn")] + result.reasons[("t", "ssn")].short
    assert [v for v in SSNS if str(v) in text] == []
