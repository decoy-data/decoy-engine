"""One small job with a `when:` rule, read from a CSV or a Parquet file, on every route."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import SourceFacts, build_source_facts
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

ROUTES: dict[str, dict[str, Any]] = {
    "default": {},
    "full_frame": {
        "execution_mode": "full_frame",
        "auto_chunk": False,
        "tuning": RunTuning(unified_slice=False),
    },
    "sequential": {"execution_mode": "sequential"},
    "chunked": {"auto_chunk": True, "chunk_size_rows": 2, "auto_chunk_threshold_rows": 1},
}
# The two modes that take no such job, or only with a sink: the type refusal comes first there.
STRICT_MODES: dict[str, dict[str, Any]] = {
    "stream": {"execution_mode": "stream"},
    "out_of_core": {"execution_mode": "out_of_core"},
}
SECRETS = ["s0", "s1", "s2", "s3"]
IDS = [7, 14, 700, 9]


def table_of(k: pa.Array, **extra: Any) -> pa.Table:
    return pa.table({"k": k, "z": SECRETS, **extra})


def text_ids() -> pa.Table:
    return table_of(pa.array([str(i) for i in IDS]))


def number_ids(kind: pa.DataType | None = None) -> pa.Table:
    return table_of(pa.array(IDS, pa.int64()).cast(kind or pa.int64()))


class Sink:
    """Records what a run hands over. `written` only grows: an abort does not clear it."""

    def __init__(self) -> None:
        self.written: list[str] = []
        self.commits = 0
        self.aborts = 0

    def write(self, table: str, data: pa.Table) -> None:
        self.written.append(table)

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self.written.append(table)
        for _batch in batches:
            pass

    def commit(self) -> None:
        self.commits += 1

    def abort(self) -> None:
        self.aborts += 1


def job(
    folder: Path,
    fmt: str,
    table: pa.Table,
    when: str,
    *,
    transforms: list[dict[str, Any]] | None = None,
    declared: dict[str, dict[str, Any]] | None = None,
    edge: bool = False,
) -> dict[str, Any]:
    """The validated config of table `t`: `z` is redacted under `when`, the rest passes through."""
    tables = {"t": table}
    if edge:
        tables = {"a_parent": pa.table({"x": ["1"]}), "b_child": pa.table({"x": ["1"]}), "t": table}
    sources, targets, entries = {}, {}, []
    for name, data in tables.items():
        path = folder / f"{name}.{fmt}"
        if fmt == "csv":
            pacsv.write_csv(data, path)
        else:
            pq.write_table(data, path)
        header = {"has_header": True} if fmt == "csv" else {}
        sources[name] = {"type": "file", "format": fmt, "path": str(path), **header}
        targets[name] = {"type": "file", "format": "csv", "path": str(folder / f"{name}.out.csv")}
        columns: list[dict[str, Any]] = []
        for column in data.column_names:
            rule: dict[str, Any] = {"name": column, "strategy": "passthrough"}
            if column == "z":
                rule = {"name": "z", "strategy": "redact", "when": when}
            columns.append({**rule, **(declared or {}).get(column, {})})
        entry: dict[str, Any] = {"name": name, "columns": columns}
        if name == "t" and transforms:
            entry["transforms"] = transforms
        entries.append(entry)
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "targets": targets,
        "tables": entries,
    }
    if edge:
        config["relationships"] = [
            {
                "parent": {"table": "a_parent", "columns": ["x"]},
                "children": [{"table": "b_child", "columns": ["x"]}],
                "orphan_policy": "preserve",
                "namespace": "edge",
            }
        ]
    return PipelineConfig.model_validate(config).model_dump()


def facts(config: dict[str, Any]) -> SourceFacts:
    """What `decoy validate` can know: the footer of each Parquet file, and nothing of a CSV."""
    return build_source_facts(
        caller={
            name: pq.read_schema(spec["path"])
            for name, spec in config["sources"].items()
            if spec["format"] == "parquet"
        }
    )


def run(config: dict[str, Any], route: str, **kwargs: Any) -> Any:
    sources = {name: build_lazy_source(name, spec) for name, spec in config["sources"].items()}
    return run_pipeline(
        config,
        sources=sources,
        engine_version="when-types",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **{**ROUTES, **STRICT_MODES}[route],
        **kwargs,
    )


def masked_rows(config: dict[str, Any], route: str) -> list[int]:
    out = run(config, route).outputs["t"]["z"].to_pylist()
    assert all(value in (secret, "REDACTED") for value, secret in zip(out, SECRETS, strict=True))
    return [i for i, value in enumerate(out) if value == "REDACTED"]
