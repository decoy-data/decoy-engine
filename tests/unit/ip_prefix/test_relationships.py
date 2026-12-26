"""T11: `ip_prefix` as a payload column of both tables of a relationship job."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.ip_prefix import _run as r

PARENT = ["198.51.100.23", "::ffff:198.51.100.24", "2001:DB8::1", "bad", None]
# Every parent address in another text form where it has one, and one with no partner.
CHILD = ["2001:0db8::0001", "::ffff:198.51.100.23", "198.51.100.24", "203.0.113.9", None]
MODES: list[dict[str, Any]] = [
    {"execution_mode": "full_frame"},
    {"execution_mode": "sequential"},
    {"execution_mode": "auto", "out_of_core_threshold_rows": 1},
    {"execution_mode": "full_frame", "tuning": RunTuning(unified_slice=False)},
]


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    sources = {
        "parent": pa.table({"id": [f"p{i}" for i in range(5)], "ip": PARENT}),
        "child": pa.table({"owner": [f"p{i}" for i in range(5)], "ip": CHILD}),
    }
    paths = {name: str(tmp_path / f"{name}.parquet") for name in sources}
    for name, table in sources.items():
        pq.write_table(table, paths[name])
    key = {"strategy": "hash", "namespace": "k", "dtype": "string"}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {n: {"type": "file", "format": "parquet", "path": p} for n, p in paths.items()},
        "targets": {
            n: {"type": "file", "format": "parquet", "path": p + ".out"} for n, p in paths.items()
        },
        "tables": [
            {"name": "parent", "columns": [{"name": "id", **key}, r.column()]},
            {"name": "child", "columns": [{"name": "owner", **key}, r.column()]},
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["owner"]}],
                "orphan_policy": "remap",
                "namespace": "k",
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), sources


def _run(config: dict[str, Any], sources: dict[str, pa.Table], **options: Any) -> Any:
    return run_pipeline(
        config,
        sources=sources,
        engine_version="t",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **options,
    )


def test_every_relationship_route_writes_equal_tables(tmp_path: Path) -> None:
    config, sources = _job(tmp_path)
    results = [_run(config, sources, **mode) for mode in MODES]
    for result in results[1:]:
        for name in sources:
            assert result.outputs[name].equals(results[0].outputs[name])
    parent = results[0].outputs["parent"].column("ip").to_pylist()
    child = results[0].outputs["child"].column("ip").to_pylist()
    assert child[:3] == [parent[2], parent[0], parent[1]]
    assert child[3] == r.oracle("203.0.113.9")
    assert child[4] is None


def test_stream_masks_a_payload_column_beside_hash_keys(tmp_path: Path) -> None:
    config, sources = _job(tmp_path)
    target = tmp_path / "out"
    _run(
        config,
        {n: LazySource(Path(config["sources"][n]["path"])) for n in sources},
        sink=ParquetTransactionalSink(target),
        execution_mode="stream",
        chunk_size_rows=2,
    )
    whole = _run(config, sources, execution_mode="full_frame")
    for name in sources:
        streamed = pq.read_table(target / f"{name}.parquet").to_pylist()
        assert streamed == whole.outputs[name].to_pylist()


def test_forced_out_of_core_refuses_the_strategy_on_a_payload_column(tmp_path: Path) -> None:
    config, sources = _job(tmp_path)
    with pytest.raises(ConfigError, match="out_of_core_strategy_unsupported"):
        _run(config, sources, execution_mode="out_of_core")
