"""E6b: the failed cell is value-bearing only in the quarantine file, never in the worker envelope."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import _isolated_worker
from tests.integration.row_errors._jobs import BIG, int_job


def _payload(tmp_path: Path, *, quarantine: bool) -> dict[str, Any]:
    config, _sources, _q = int_job(tmp_path, quarantine=quarantine)
    src = config["sources"]["t"]
    return {
        "config": config,
        "sources": {"t": {"path": src["path"], "format": "parquet"}},
        "kwargs": {"engine_version": "e6b", "execution_mode": "full_frame"},
        "mem_cap_bytes": None,
        "rlimit_kind": "data",
        "staging_output_dir": str(tmp_path / "staged"),
    }


def test_completed_run_envelope_holds_five_metadata_fields_and_no_cell(tmp_path: Path) -> None:
    envelope = _isolated_worker._run(_payload(tmp_path, quarantine=True))
    assert envelope["outcome"] == "completed"
    [entry] = envelope["row_errors"]
    assert set(entry) == {"table", "column", "row_index", "trigger", "reason"}
    assert (entry["table"], entry["column"], entry["row_index"], entry["trigger"]) == (
        "t",
        "code",
        1,
        "mask_error",
    )
    assert str(BIG) not in json.dumps(envelope, default=str)


def test_uncovered_run_failure_envelope_carries_the_safe_text_only(tmp_path: Path) -> None:
    envelope = _isolated_worker._run(_payload(tmp_path, quarantine=False))
    assert envelope["outcome"] == "crashed"
    assert envelope["error"].startswith("RowErrorsFailedError")
    assert str(BIG) not in json.dumps(envelope, default=str)


def test_an_allocation_failure_while_setting_the_cell_aside_stays_oom_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution import _row_errors

    def failing(*_a: Any, **_k: Any) -> Any:
        raise pa.ArrowMemoryError(f"malloc of size {BIG} failed")

    monkeypatch.setattr(_row_errors, "_with_cells_missing", failing)
    envelope = _isolated_worker._run(_payload(tmp_path, quarantine=True))
    assert envelope["outcome"] == "oom_killed"
    assert str(BIG) not in json.dumps(envelope, default=str)
