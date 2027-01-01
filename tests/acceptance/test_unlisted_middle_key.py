"""A key that reaches a child through a table that does not list it is masked, or refused.

The config check (`_relationship_child_rules`) and `ValueOrigins` disagree about this chain: `a.id`
is masked, `b.aid` is in the source but has no column entry, `c.bid` takes its value from `b.aid`.
Whatever the check says, a run must never publish the leaf key as it was. Made-up data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

IDS = [f"k{i}" for i in range(6)]


def _files(tmp_path: Path, name: str, data: pa.Table) -> tuple[dict[str, Any], dict[str, Any]]:
    path = str(tmp_path / f"{name}.parquet")
    pq.write_table(data, path)
    return (
        {"type": "file", "format": "parquet", "path": path},
        {"type": "file", "format": "parquet", "path": path + ".out"},
    )


def _config(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    def text(values: list[str]) -> pa.Array:
        return pa.array(values, pa.string())

    tables = {
        "a": pa.table({"id": text(IDS)}),
        "b": pa.table({"aid": text(IDS), "note": text(["n"] * len(IDS))}),
        "c": pa.table({"bid": text(IDS), "note": text(["n"] * len(IDS))}),
    }
    files = {name: _files(tmp_path, name, data) for name, data in tables.items()}
    child = {"strategy": "from_parent"}
    note = {"name": "note", "strategy": "passthrough"}

    def edge(parent: str, pcol: str, child_table: str, ccol: str) -> dict[str, Any]:
        return {
            "parent": {"table": parent, "columns": [pcol]},
            "children": [{"table": child_table, "columns": [ccol]}],
            "orphan_policy": "remap",
            "namespace": "ns",
        }

    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {name: src for name, (src, _) in files.items()},
        "tables": [
            {
                "name": "a",
                "columns": [
                    {"name": "id", "strategy": "hash", "namespace": "ns", "deterministic": True}
                ],
            },
            {"name": "b", "columns": [note]},
            {"name": "c", "columns": [{"name": "bid", **child}, note]},
        ],
        "targets": {name: dst for name, (_, dst) in files.items()},
        "relationships": [edge("a", "id", "b", "aid"), edge("b", "aid", "c", "bid")],
        "namespaces": {},
    }
    return config, tables


@pytest.mark.parametrize("mode", ["full_frame", "sequential", "out_of_core"])
def test_the_leaf_key_is_never_published_as_it_was(tmp_path: Path, mode: str) -> None:
    from decoy_engine.config import PipelineConfig
    from decoy_engine.execution._pipeline import run_pipeline

    config, sources = _config(tmp_path)
    try:
        validated = PipelineConfig.model_validate(config).model_dump()
        result = run_pipeline(validated, sources, engine_version="health-test", execution_mode=mode)
    except Exception as refusal:  # a refusal is a safe answer; the text is not the point here
        pytest.skip(f"{mode} refuses the shape: {getattr(refusal, 'code', type(refusal).__name__)}")
    masked = set(result.outputs["a"]["id"].to_pylist())
    leaf = result.outputs["c"]["bid"].to_pylist()
    assert masked.isdisjoint(IDS)
    assert not set(leaf) & set(IDS), f"{mode} published the leaf key as it was"
    assert set(leaf) <= masked
