"""One FK job with an `email_mask` key and `email_mask` payload columns."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from tests.unit.email_mask import _run as r


def _fk_job(tmp_path: Path, keep: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    keys = [f"user{i}@acme.com" for i in range(12)]
    parent = pa.table({"email": pa.array(keys), "contact": pa.array(keys[::-1])})
    child = pa.table(
        {"owner": pa.array(keys[::-1] + keys[:3]), "cc": pa.array(keys[::-1] + keys[:3])}
    )
    sources = {"parent": parent, "child": child}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            name: {
                "type": "file",
                "format": "parquet",
                "path": r.write(table, tmp_path / f"{name}.parquet"),
            }
            for name, table in sources.items()
        },
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{name}.out")}
            for name in sources
        },
        "tables": [
            {"name": "parent", "columns": [r.column(keep), r.column(keep, "contact")]},
            {"name": "child", "columns": [r.column(keep, "owner"), r.column(keep, "cc")]},
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["email"]},
                "children": [{"table": "child", "columns": ["owner"]}],
                "orphan_policy": "remap",
                "namespace": r.NAMESPACE,
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), sources


@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_an_fk_job_masks_key_and_payload_alike(keep: str, tmp_path: Path) -> None:
    cfg, sources = _fk_job(tmp_path, keep)

    def run(mode: str) -> Any:
        return run_pipeline(
            cfg, sources=sources, engine_version=r.ENGINE_VERSION, execution_mode=mode
        )

    full, seq = run("full_frame"), run("sequential")
    assert seq.quality_metrics["execution"]["execution_mode"] == "sequential"
    for name in ("parent", "child"):
        assert full.outputs[name].equals(seq.outputs[name])
    parent = dict(
        zip(
            sources["parent"]["email"].to_pylist(),
            full.outputs["parent"]["email"].to_pylist(),
            strict=True,
        )
    )
    want = [parent[v] for v in sources["child"]["owner"].to_pylist()]
    assert full.outputs["child"]["owner"].to_pylist() == want
    assert full.outputs["child"]["cc"].to_pylist() == want
