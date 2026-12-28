"""A table as a folder of parts and as one file, and the configs that read each."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine.config import PipelineConfig

# Uneven, with an empty part in the middle.
CUTS = (0, 7, 7, 40, 64)


def table(rows: int = 64, start: int = 0) -> pa.Table:
    ids = range(start, start + rows)
    return pa.table(
        {
            "id": pa.array([f"k{i:05d}" for i in ids]),
            "n": pa.array([None if i % 9 == 0 else i for i in ids], type=pa.int64()),
            "cat": pa.array([("a", "b", "c")[i % 3] for i in ids]),
        }
    )


def write_folder(folder: Path, data: pa.Table, cuts: tuple[int, ...] = CUTS) -> Path:
    folder.mkdir(exist_ok=True)
    for index, (low, high) in enumerate(pairwise(cuts)):
        pq.write_table(data.slice(low, high - low), folder / f"part-{index:03d}.parquet")
    return folder


def write_both(tmp_path: Path, name: str, data: pa.Table) -> tuple[Path, Path]:
    single = tmp_path / f"{name}.parquet"
    pq.write_table(data, single)
    cuts = (0, data.num_rows // 9, data.num_rows // 9, data.num_rows * 2 // 3, data.num_rows)
    return write_folder(tmp_path / f"{name}_parts", data, cuts), single


def descriptor(path: Path, *, parts: bool) -> dict[str, Any]:
    found: dict[str, Any] = {"type": "file", "format": "parquet", "path": str(path)}
    if parts:
        found["parts"] = "*.parquet"
    return found


def config(
    sources: dict[str, dict[str, Any]], tables: list[dict[str, Any]], out: Path, **extra: Any
) -> dict[str, Any]:
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": tables,
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(out / f"{name}.parquet")}
            for name in sources
        },
        **extra,
    }
    return PipelineConfig.model_validate(raw).model_dump()


def column(name: str, strategy: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "strategy": strategy, **extra}


ONE_TABLE = [
    {
        "name": "t",
        "columns": [
            column("id", "hash", namespace="ns_id"),
            column("n", "passthrough"),
            column("cat", "shuffle", namespace="ns_cat"),
        ],
    }
]
