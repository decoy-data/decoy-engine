"""The same IDs as text in a CSV file and as numbers in a Parquet file that declares them."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

NEAR_FLOAT_EDGE = 2**53 + 1
IDS = [7000001, -14, None, NEAR_FLOAT_EDGE, 0, 7000001]
# Each stored type with IDs only it can hold, a negative one where it can, and an empty cell.
STORED: dict[str, pa.Array] = {
    "int8": pa.array([7, -128, None, 127], pa.int8()),
    "int64": pa.array([NEAR_FLOAT_EDGE, None, 2**63 - 1, -(2**63)], pa.int64()),
    "uint64": pa.array([2**63 + 1, None, 2**64 - 1, 0], pa.uint64()),
    "decimal38": pa.array(
        [Decimal(10**38 - 1), None, Decimal(-(10**37)), Decimal(7)], pa.decimal128(38, 0)
    ),
    "long": pa.array([7000001, None, -70000012, NEAR_FLOAT_EDGE], pa.int64()),
    "all_empty": pa.array([None, None, None], pa.int64()),
}
ROUTES: dict[str, dict[str, Any]] = {
    "default": {},
    "full_frame": {
        "execution_mode": "full_frame",
        "auto_chunk": False,
        "tuning": RunTuning(unified_slice=False),
    },
    "sequential": {"execution_mode": "sequential"},
    "chunked": {"auto_chunk": True, "chunk_size_rows": 2, "auto_chunk_threshold_rows": 1},
    "out_of_core": {"execution_mode": "out_of_core"},
}


def digits(numbers: pa.Array) -> pa.Array:
    return pa.array([None if v is None else str(int(v)) for v in numbers.to_pylist()], pa.string())


def write(path: Path, table: pa.Table) -> dict[str, Any]:
    """`table` as a source file; a Parquet source declares every number column as text."""
    fmt = path.suffix[1:]
    source: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        pacsv.write_csv(table, path)
        return {**source, "has_header": True}
    pq.write_table(table, path)
    numbers = [f.name for f in table.schema if not pa.types.is_string(f.type)]
    return {**source, "read_as_text": numbers}


def validated(
    folder: Path, sources: dict[str, Any], tables: dict[str, Any], **extra: Any
) -> dict[str, Any]:
    targets = {
        name: {"type": "file", "format": "csv", "path": str(folder / f"{name}.out.csv")}
        for name in sources
    }
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": targets,
        "tables": [{"name": name, "columns": columns} for name, columns in tables.items()],
        **extra,
    }
    return PipelineConfig.model_validate(config).model_dump()


def run(config: dict[str, Any], route: str, **kwargs: Any) -> Any:
    return run_pipeline(
        config,
        sources={n: build_lazy_source(n, spec) for n, spec in config["sources"].items()},
        engine_version="read-as-text",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **{**ROUTES[route], **kwargs},
    )
