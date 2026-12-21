"""E6b: validators judge the unfiltered output, where a failed cell is already missing.

A `column_in_set` with `allow_null: false` can now reject a row whose raw value passed, and a
cell-tier `leak_check` that matched only the raw failed cell now passes. The mask error still
removes the row or fails the job.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine.errors import ValidatorFailedError
from decoy_engine.execution._pipeline import run_pipeline
from tests.integration.row_errors._jobs import BIG, int_job, jsonl

_IN_SET = {
    "name": "column_in_set",
    "columns": {"t": ["code"]},
    "params": {"allowed_values": ["102"], "allow_null": False},
}


def test_covered_triggers_use_validator_first_attribution_and_keep_the_exact_integer(
    tmp_path: Path,
) -> None:
    cfg, sources, qpath = int_job(tmp_path, validators=[_IN_SET])
    cfg["quarantine"]["triggers"] = ["validation_fail", "mask_error"]
    result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    entries = jsonl(qpath)
    assert [e["_quarantine_trigger"] for e in entries] == ["validation_fail", "validation_fail"]
    assert entries[0]["code"] == BIG and entries[1]["code"] is None
    assert result.outputs["t"].column("code").to_pylist() == ["102"]


def test_with_only_mask_error_covered_the_validator_fails_the_job_before_publication(
    tmp_path: Path,
) -> None:
    cfg, sources, qpath = int_job(tmp_path, validators=[_IN_SET])
    with pytest.raises(ValidatorFailedError):
        run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert not (tmp_path / "t.out.parquet").exists() and not qpath.exists()


def test_a_leak_check_that_matched_only_the_failed_cell_passes_and_the_row_is_quarantined(
    tmp_path: Path,
) -> None:
    cfg, sources, qpath = int_job(tmp_path, validators=[{"name": "leak_check"}])
    result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert result.outputs["t"].column("code").to_pylist() == ["102", None]
    [entry] = jsonl(qpath)
    assert entry["code"] == BIG and entry["_quarantine_trigger"] == "mask_error"
