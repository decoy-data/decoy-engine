"""Post-mask verification keeps an Arrow float32 at its own width and reads date32 as days.

All values are made up."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.verification.postmask import (
    from_table,
    post_scan_verdict,
    run_post_mask,
    run_post_mask_tables,
)
from decoy_engine.verification.postmask._column_facts import column_facts

LIMIT = "256MB"


def _cfg(*columns: tuple[str, str]) -> dict:
    return {
        "version": 2,
        "tables": [{"name": "t", "columns": [{"name": c, "strategy": s} for c, s in columns]}],
    }


def _batch(src: pa.Table, out: pa.Table, config: dict, scratch: Path) -> dict:
    return run_post_mask_tables(
        {"t": from_table("t", src)},
        {"t": from_table("t", out)},
        config=config,
        keys=(),
        scratch=scratch,
        memory_limit=LIMIT,
    )


def test_a_float32_column_copied_to_text_is_not_masked(tmp_path: Path) -> None:
    src = pa.table({"n": pa.array([0.1, 0.2, 0.3], pa.float32())})
    out = pa.table({"n": pc.cast(src["n"], pa.string())})
    assert out["n"].to_pylist() == ["0.1", "0.2", "0.3"]
    report = _batch(src, out, _cfg(("n", "redact")), tmp_path)
    assert report["fail_count"] >= 1


def test_a_changed_float32_column_still_passes_redact(tmp_path: Path) -> None:
    src = pa.table({"n": pa.array([0.1, 0.2, 0.3], pa.float32())})
    out = pa.table({"n": pa.array(["x", "y", "z"])})
    report = _batch(src, out, _cfg(("n", "redact")), tmp_path)
    assert report["fail_count"] == 0


def test_a_passthrough_date32_column_is_verified_without_a_check_error(tmp_path: Path) -> None:
    days = [dt.date(2020, 1, 1), dt.date(2021, 6, 30), None]
    table = pa.table({"d": pa.array(days, pa.date32())})
    report = _batch(table, table, _cfg(("d", "passthrough")), tmp_path)
    assert "check_error" not in json.dumps(report, default=str)
    assert post_scan_verdict(report).blocking is False
    facts = column_facts(
        from_table("t", table), from_table("t", table), ["d"], scratch=tmp_path, memory_limit=LIMIT
    )["d"]
    assert facts.distinct_error is None


def test_a_nan_in_a_nullable_float_key_is_a_null_key() -> None:
    nan = pd.Series([0.0], dtype="Float64") / pd.Series([0.0], dtype="Float64")
    key = pd.concat([pd.Series([1.0, 2.0], dtype="Float64"), nan], ignore_index=True)
    parent = pd.DataFrame({"id": [1, 2]})
    child = pd.DataFrame({"pid": key})
    config = {
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ]
    }
    frames = {"p": parent, "c": child}
    (f,) = run_post_mask(frames, frames, config=config)["fk_preservation"]
    assert (f["severity"], f["orphan_count"], f["total_child_rows"]) == ("info", 0, 2)
