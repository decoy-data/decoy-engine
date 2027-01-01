"""The shapes on which the child-key check and `ValueOrigins` disagree do not reach an output.

- A key column that the config does not list (`b.aid` below) is an undeclared source column: every
  route refuses the job before it writes anything.
- A `remap` edge below a `from_parent` key cannot mint an orphan: the run refuses it.

So the disagreement (`tests/unit/plan/checks/relationship_walks/test_walks_agree.py` leaves these shapes
out) never publishes a key as it was. Made-up data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

IDS = [f"k{i}" for i in range(4)]


def _text(values: list[str]) -> pa.Array:
    return pa.array(values, pa.string())


def _files(tmp_path: Path, name: str, data: pa.Table) -> tuple[dict[str, Any], dict[str, Any]]:
    path = str(tmp_path / f"{name}.parquet")
    pq.write_table(data, path)
    return (
        {"type": "file", "format": "parquet", "path": path},
        {"type": "file", "format": "parquet", "path": path + ".out"},
    )


def _config(
    tmp_path: Path, policy: str, *, list_middle: bool
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    tables = {
        "a": pa.table({"id": _text(IDS)}),
        "b": pa.table({"aid": _text([*IDS, "ob"]), "note": _text(["n"] * 5)}),
        "c": pa.table({"bid": _text([*IDS, "ob", "oc"]), "note": _text(["n"] * 6)}),
    }
    files = {name: _files(tmp_path, name, data) for name, data in tables.items()}
    from_parent = {"strategy": "from_parent"}
    note = {"name": "note", "strategy": "passthrough"}
    middle = [{"name": "aid", **from_parent}, note] if list_middle else [note]

    def edge(parent: str, pcol: str, child: str, ccol: str) -> dict[str, Any]:
        return {
            "parent": {"table": parent, "columns": [pcol]},
            "children": [{"table": child, "columns": [ccol]}],
            "orphan_policy": policy,
            "namespace": "ns",
        }

    hashed = {"name": "id", "strategy": "hash", "namespace": "ns", "deterministic": True}
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {name: src for name, (src, _) in files.items()},
        "tables": [
            {"name": "a", "columns": [hashed]},
            {"name": "b", "columns": middle},
            {"name": "c", "columns": [{"name": "bid", **from_parent}, note]},
        ],
        "targets": {name: dst for name, (_, dst) in files.items()},
        "relationships": [edge("a", "id", "b", "aid"), edge("b", "aid", "c", "bid")],
        "namespaces": {},
    }
    return config, tables


def _run(config: dict[str, Any], sources: dict[str, pa.Table], mode: str) -> Any:
    from decoy_engine.config import PipelineConfig
    from decoy_engine.execution._pipeline import run_pipeline

    validated = PipelineConfig.model_validate(config).model_dump()
    return run_pipeline(validated, sources, engine_version="health-test", execution_mode=mode)


@pytest.mark.parametrize("mode", ["full_frame", "sequential", "out_of_core"])
def test_a_key_column_the_config_does_not_list_is_refused(tmp_path: Path, mode: str) -> None:
    config, sources = _config(tmp_path, "preserve", list_middle=False)
    with pytest.raises(Exception, match="") as refusal:
        _run(config, sources, mode)
    assert getattr(refusal.value, "code", None) == "source_file.undeclared_column"


@pytest.mark.parametrize("mode", ["full_frame", "sequential"])
def test_a_remap_below_a_from_parent_key_is_refused(tmp_path: Path, mode: str) -> None:
    config, sources = _config(tmp_path, "remap", list_middle=True)
    with pytest.raises(Exception, match="") as refusal:
        _run(config, sources, mode)
    assert getattr(refusal.value, "code", None) == "unsupported_strategy"


@pytest.mark.parametrize("mode", ["full_frame", "sequential"])
def test_the_same_chain_under_preserve_masks_every_key(tmp_path: Path, mode: str) -> None:
    config, sources = _config(tmp_path, "preserve", list_middle=True)
    result = _run(config, sources, mode)
    masked = set(result.outputs["a"]["id"].to_pylist())
    assert masked.isdisjoint(IDS)
    assert set(result.outputs["c"]["bid"].to_pylist()[: len(IDS)]) == masked
