"""One small job builder for the `letter_case` acceptance tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import ExecutionResult
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

ENGINE_VERSION = "output-case"


def faker(name: str, provider: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": "faker", "provider": provider, **extra}


def config(
    tmp_path: Path,
    tables: dict[str, list[dict[str, Any]]],
    relationships: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The validated dump of a job over `<table>.parquet` files under `tmp_path`."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 5, "post_validation": False},
        "sources": {},
        "targets": {},
        "tables": [{"name": n, "columns": c} for n, c in tables.items()],
    }
    if relationships:
        raw["relationships"] = relationships
    for name in tables:
        for side, stem in (("sources", name), ("targets", f"{name}_out")):
            path = str(tmp_path / f"{stem}.parquet")
            raw[side][name] = {"type": "file", "format": "parquet", "path": path}
    return PipelineConfig.model_validate(raw).model_dump()


def run(cfg: dict[str, Any], data: dict[str, pa.Table], **kwargs: Any) -> ExecutionResult:
    for name, table in data.items():
        pq.write_table(table, cfg["sources"][name]["path"])
    kwargs.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    return run_pipeline(cfg, data, engine_version=ENGINE_VERSION, **kwargs)


def outputs(cfg: dict[str, Any], result: ExecutionResult, table: str) -> pa.Table:
    """The delivered table of a run, from memory or from its target file."""
    found = result.outputs.get(table)
    return found if found is not None else pq.read_table(cfg["targets"][table]["path"])


def deliver(
    cfg: dict[str, Any], data: dict[str, pa.Table], table: str = "t", **kwargs: Any
) -> dict[str, list[Any]]:
    """Run the job and return one delivered table as plain lists."""
    return outputs(cfg, run(cfg, data, **kwargs), table).to_pydict()
