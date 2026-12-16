"""KEY-ONE E3: shared builders for the value-keyed `faker` acceptance tests.

The plan's `people` fixture and base config `K` (a mask table `people`, `id` passthrough, and a
default `faker` rule on `first_name` and `city`, no `seed`) are built here once.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_one._digests import PEOPLE, faker_column

FIRST = faker_column("first_name", "person_first_name")
CITY = faker_column("city", "address_city")


def k_columns(**per_rule: dict[str, Any]) -> list[dict[str, Any]]:
    """`K`: `id` passthrough plus the two default `faker` rules; `per_rule` adds keys by column."""
    return [
        {"name": "id", "strategy": "passthrough"},
        {**FIRST, **per_rule.get("first_name", {})},
        {**CITY, **per_rule.get("city", {})},
    ]


def one_table_config(
    columns: list[dict[str, Any]],
    tmp_path: Path,
    *,
    seed: int | None = None,
    table: str = "people",
) -> dict[str, Any]:
    settings: dict[str, Any] = {} if seed is None else {"seed": seed}
    return {
        "version": 2,
        "global_settings": settings,
        "sources": {
            table: {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / f"{table}.csv"),
            }
        },
        "tables": [{"name": table, "columns": columns}],
        "targets": {table: {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }


def write_people(tmp_path: Path, data: dict[str, list[Any]] | None = None) -> pa.Table:
    """Write the source CSV the profile step reads and return the same rows as a table."""
    table = pa.table(data if data is not None else PEOPLE)
    pacsv.write_csv(table, tmp_path / "people.csv")
    return table


def rows_by_id(
    columns: list[dict[str, Any]],
    tmp_path: Path,
    *,
    data: dict[str, list[Any]] | None = None,
    seed: int | None = None,
    key_provider: Any = THROWAWAY_KEY_PROVIDER,
    **run_kwargs: Any,
) -> dict[str, dict[str, Any]]:
    """Run one `people` table and return its output rows keyed by `id`."""
    table = write_people(tmp_path, data)
    dump = PipelineConfig.model_validate(
        one_table_config(columns, tmp_path, seed=seed)
    ).model_dump()
    result = run_pipeline(
        dump,
        sources={"people": table},
        engine_version="key-one-e3",
        key_provider=key_provider,
        **run_kwargs,
    )
    return {row["id"]: row for row in result.outputs["people"].to_pylist()}


def written_out_k() -> list[dict[str, Any]]:
    """`K` with the default spelled out: `deterministic: true` and the `<table>.<column>` names."""
    return k_columns(
        first_name={
            "deterministic": True,
            "namespace": "kind/person_first_name/default/10000/default",
        },
        city={"deterministic": True, "namespace": "kind/address_city/default/10000/default"},
    )


def key_column(name: str, mode: str, *, hashed: bool = False) -> dict[str, Any]:
    """The keyed FK column: the default faker on the sequential route; `hash` out-of-core, whose
    parent-key surface admits only hash, redact, truncate and passthrough."""
    if mode == "out_of_core" or hashed:
        return {"name": name, "strategy": "hash", "namespace": "k_ns"}
    return faker_column(name, "person_first_name")


def fk_output(
    tmp_path: Path,
    parent: pa.Array,
    child: pa.Array,
    mode: str,
    *,
    policy: str = "remap",
    hashed: bool = False,
) -> dict[str, Any]:
    """Run a default-faker parent key and a child FK under `orphan_policy`, on one route.

    Returns the child's FK output by row label. `mode` is `sequential`, `auto` (in-memory tables
    under `execution_mode="auto"`) or `out_of_core`; `hashed` keys the sequential routes with `hash`.
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    parent_table = pa.table({"k": parent})
    child_table = pa.table({"row": [f"r{i}" for i in range(len(child))], "k_ref": child})
    for name, table in (("parent", parent_table), ("child", child_table)):
        pq.write_table(table, tmp_path / f"{name}.parquet")
    source = {"type": "file", "format": "parquet"}
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {**source, "path": str(tmp_path / f"{n}.parquet")} for n in ("parent", "child")
        },
        "tables": [
            {"name": "parent", "columns": [key_column("k", mode, hashed=hashed)]},
            {
                "name": "child",
                "columns": [
                    {"name": "row", "strategy": "passthrough"},
                    key_column("k_ref", mode, hashed=hashed),
                ],
            },
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.out.parquet")}
            for n in ("parent", "child")
        },
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["k"]},
                "children": [{"table": "child", "columns": ["k_ref"]}],
                "orphan_policy": policy,
                "namespace": "k_ns",
            }
        ],
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    kwargs: dict[str, Any] = {}
    if mode == "out_of_core":
        published = tmp_path / "published"
        sources: dict[str, Any] = {
            n: LazySource(path=tmp_path / f"{n}.parquet") for n in ("parent", "child")
        }
        kwargs["sink"] = ParquetTransactionalSink(published)
    else:
        sources = {"parent": parent_table, "child": child_table}
    result = run_pipeline(
        dump,
        sources=sources,
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode=mode,
        **kwargs,
    )
    child_out = (
        pq.read_table(published / "child.parquet")
        if mode == "out_of_core"
        else result.outputs["child"]
    )
    return {r["row"]: r["k_ref"] for r in child_out.to_pylist()}
