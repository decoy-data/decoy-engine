"""E6b: a REMAP orphan whose parent handler cannot mask its key, on the full-frame route.

The parent key is masked by `date_shift`. The child holds one parent key and one orphan that is not
a date, so minting its replacement fails. Covered, the child row is quarantined with the orphan key
and the other row stays; uncovered, the job raises before anything is published.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._pipeline import run_pipeline
from tests.integration.test_fk_sequential_row_error_leak import _key_error_config, _sources

_ORPHAN = "orphan-key"


def _config(tmp_path: Path, quarantine: dict[str, Any] | None) -> dict[str, Any]:
    config = _key_error_config(tmp_path, orphan_policy="remap", quarantine=quarantine)
    pq.write_table(
        pa.table({"id": ["2020-01-01", "2020-02-01"]}), config["sources"]["parent"]["path"]
    )
    pq.write_table(
        pa.table({"id": ["c0", "c1"], "parent_id": ["2020-01-01", _ORPHAN]}),
        config["sources"]["child"]["path"],
    )
    return config


def test_covered_failed_remap_key_quarantines_its_child_row(tmp_path: Path) -> None:
    qpath = tmp_path / "q.jsonl"
    config = _config(
        tmp_path,
        {"enabled": True, "output_path": str(qpath), "triggers": ["format_error"]},
    )
    result = run_pipeline(
        config, _sources(config), engine_version="0.1.0", execution_mode="full_frame"
    )
    assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
    child = result.outputs["child"]
    assert child.column("id").to_pylist() == ["c0"]
    assert _ORPHAN not in child.column("parent_id").to_pylist()
    entries = [json.loads(x) for x in qpath.read_text().splitlines()]
    [entry] = [e for e in entries if e["_source_table"] == "child"]
    assert entry["id"] == "c1" and entry["parent_id"] is None


def test_uncovered_failed_remap_key_refuses_before_publication(tmp_path: Path) -> None:
    config = _config(tmp_path, None)
    with pytest.raises(RowErrorsFailedError) as exc:
        run_pipeline(config, _sources(config), engine_version="0.1.0", execution_mode="full_frame")
    records = [(r.table, r.column, r.row_index, r.trigger) for r in exc.value.records]
    assert ("child", "parent_id", 1, "format_error") in records
    assert _ORPHAN not in str(exc.value)
