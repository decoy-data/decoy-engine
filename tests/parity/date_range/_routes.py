"""Route drivers for the date-range matrix: one config and one source through every route.

Each driver goes through the public entry the route has. Expected values in the tests are
literals or the output of an unconfigured run on in-range rows, never the output under test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._pipeline import run_pipeline
from tests.native._chunked_entry_support import key_provider

NS = "ns_range"
ISO = "%Y-%m-%d"
ENGINE_VERSION = "date-range"
ROUTES = ("full_frame", "auto", "sequential", "chunked", "native_chunked")
CODE = "date_outside_strategy_range"


def source_table(values: list[Any], typ: pa.DataType) -> pa.Table:
    return pa.table(
        {"d": pa.array(values, typ), "ref": pa.array([f"r{i}" for i in range(len(values))])}
    )


def _file_source(directory: Path, table: pa.Table, name: str) -> dict[str, Any]:
    path = directory / f"{name}.parquet"
    pq.write_table(table, path)
    return {"type": "file", "format": "parquet", "path": str(path)}


def config(
    directory: Path,
    table: pa.Table,
    *,
    strategy: str,
    provider_config: dict[str, Any],
    quarantine: Path | None = None,
    when: str | None = None,
    parent: bool = False,
    extra_columns: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    """A one-table job, or with ``parent`` a parent/child job (which takes the sequential route)."""
    column: dict[str, Any] = {
        "name": "d",
        "strategy": strategy,
        "namespace": NS,
        "provider_config": provider_config,
    }
    if when is not None:
        column["when"] = when
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {"t": _file_source(directory, table, "t")},
        "targets": {"t": {"type": "file", "format": "csv", "path": "/dev/null.t"}},
        "tables": [
            {
                "name": "t",
                "columns": [column, {"name": "ref", "strategy": "passthrough"}, *extra_columns],
            }
        ],
        "relationships": [],
        "namespaces": {},
    }
    if parent:
        parent_table = pa.table({"id": table.column("ref")})
        raw["sources"]["parent"] = _file_source(directory, parent_table, "parent")
        raw["targets"]["parent"] = {"type": "file", "format": "csv", "path": "/dev/null.parent"}
        raw["tables"] = [
            {"name": "parent", "columns": [{"name": "id", "strategy": "hash", "namespace": "fk"}]},
            {
                "name": "t",
                "columns": [column, {"name": "ref", "strategy": "hash", "namespace": "fk"}],
            },
        ]
        raw["relationships"] = [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "t", "columns": ["ref"]}],
                "orphan_policy": "preserve",
                "namespace": "fk",
            }
        ]
    if quarantine is not None:
        raw["quarantine"] = {
            "enabled": True,
            "output_path": str(quarantine),
            "triggers": ["format_error"],
        }
    return PipelineConfig.model_validate(raw).model_dump()


def run_route(
    route: str,
    cfg: dict[str, Any],
    table: pa.Table,
    *,
    sink: Any = None,
    chunk: int = 2,
    secret: bytes | None = None,
) -> pa.Table:
    """The masked table of ``t`` on ``route``. A refusal raises."""
    provider = key_provider() if secret is None else key_provider(secret)
    if route in ("chunked", "native_chunked"):
        chunks = [table.slice(i, chunk) for i in range(0, table.num_rows, chunk)]
        if route == "chunked":
            out = run_mask_pipeline_chunked(
                cfg,
                chunks,
                table="t",
                engine_version=ENGINE_VERSION,
                source_schema=table.schema,
                key_provider=provider,
            )
        else:
            out = run_mask_chunked(
                cfg, chunks, table="t", engine_version=ENGINE_VERSION, key_provider=provider
            )
        return pa.concat_tables(list(out))
    sources = {"t": table}
    if route == "sequential":
        sources["parent"] = pa.table({"id": table.column("ref")})
    kwargs: dict[str, Any] = {} if sink is None else {"sink": sink}
    result = run_pipeline(
        cfg,
        sources,
        engine_version=ENGINE_VERSION,
        execution_mode=route,  # type: ignore[arg-type]
        key_provider=provider,
        **kwargs,
    )
    return result.outputs["t"]


def column(table: pa.Table) -> list[Any]:
    return table.column("d").to_pylist()
