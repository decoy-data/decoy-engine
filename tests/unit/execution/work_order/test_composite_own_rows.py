"""The leakage scan counts own rows from the delivered cells, after the last writer.

A composite bundle writes its members in place, and a later writer (a joint_mask) can overwrite
one of them. The counts are taken once from the final outputs, so neither case is missed and a
valid composite job does not fail as `no_own_row_counts` under `post_validation`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._composite import CompositeHandler
from tests._declared_schema import declare_rest

ROWS = 60
MEMBERS = ("first_name", "last_name", "email")


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    src = pa.table(
        {
            "first_name": pa.array([f"Fn{i}" for i in range(ROWS)]),
            "last_name": pa.array([f"Ln{i}" for i in range(ROWS)]),
            "email": pa.array([f"e{i}@src.example" for i in range(ROWS)]),
        }
    )
    path = tmp_path / "t.parquet"
    pq.write_table(src, path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "path": str(path), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": name,
                        "strategy": "faker",
                        "provider": "composite_name_email",
                        "deterministic": True,
                        "namespace": "ns",
                        "coherent_with": [m for m in MEMBERS if m != name],
                    }
                    for name in MEMBERS
                ],
            }
        ],
    }
    cfg = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return cfg, {"t": src}


def _run(tmp_path: Path) -> Any:
    cfg, sources = _job(tmp_path)
    return run_pipeline(cfg, sources, engine_version="composite-own-rows", post_validation=True)


def test_a_clean_composite_faker_job_passes_post_validation(tmp_path: Path) -> None:
    result = _run(tmp_path)
    summary = result.quality_metrics["quality_summary"]
    not_checked = reasons.warning.LEAK_CHECK_COLUMN_NOT_CHECKED
    assert not [w for w in summary["quality_warnings"] if w["code"] == not_checked]
    assert not result.quality_metrics["failed_checks"]
    assert result.outputs["t"].column("last_name").to_pylist()[0] != "Ln0"


def test_a_composite_member_left_unchanged_fails_the_leak_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_run = CompositeHandler.run

    def leave_last_name(self: CompositeHandler, df: Any, node: Any, ctx: Any) -> Any:
        keep = df["last_name"].copy()
        out, warnings = real_run(self, df, node, ctx)
        out["last_name"] = keep
        return out, warnings

    monkeypatch.setattr(CompositeHandler, "run", leave_last_name)
    result = _run(tmp_path)
    assert "leakage" in [
        c["code"] if isinstance(c, dict) else c for c in result.quality_metrics["failed_checks"]
    ]
    leaks = [
        w
        for w in result.quality_metrics["quality_summary"]["quality_warnings"]
        if w["code"] == reasons.warning.SOURCE_VALUE_LEAK
    ]
    assert [w["column"] for w in leaks] == ["last_name"]


def _later_writer_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A composite on three members, then a joint_mask that also writes `last_name`.

    Every source surname is "Smith" and the joint_mask reference holds one row with that surname,
    so the delivered surnames are the source surnames.
    """
    src = pa.table(
        {
            "first_name": pa.array([f"Fn{i}" for i in range(ROWS)]),
            "last_name": pa.array(["Smith"] * ROWS),
            "email": pa.array([f"e{i}@src.example" for i in range(ROWS)]),
            "extra": pa.array([f"x{i}" for i in range(ROWS)]),
        }
    )
    pq.write_table(src, tmp_path / "t.parquet")
    pq.write_table(
        pa.table({"id": pa.array([1], pa.int64()), "extra": ["R"], "last_name": ["Smith"]}),
        tmp_path / "ref.parquet",
    )
    members = [
        {
            "name": name,
            "strategy": "faker",
            "provider": "composite_name_email",
            "deterministic": True,
            "namespace": "ns",
            "coherent_with": [m for m in MEMBERS if m != name],
        }
        for name in MEMBERS
    ]
    joint = {
        "name": "extra",
        "strategy": "joint_mask",
        "provider_config": {
            "key_by": "first_name",
            "columns": ["extra", "last_name"],
            "reference": f"customer:{tmp_path / 'ref.parquet'}",
        },
    }
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            "t": {"type": "file", "path": str(tmp_path / "t.parquet"), "format": "parquet"}
        },
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
        },
        "tables": [{"name": "t", "columns": [*members, joint]}],
    }
    return PipelineConfig.model_validate(declare_rest(raw)).model_dump(), {"t": src}


def test_a_later_writer_that_restores_source_values_fails_the_leak_scan(tmp_path: Path) -> None:
    cfg, sources = _later_writer_job(tmp_path)
    result = run_pipeline(cfg, sources, engine_version="later-writer", post_validation=True)
    assert set(result.outputs["t"].column("last_name").to_pylist()) == {"Smith"}
    assert "leakage" in [
        c["code"] if isinstance(c, dict) else c for c in result.quality_metrics["failed_checks"]
    ]
