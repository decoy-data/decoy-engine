"""KEY-ONE E3: shared builders for the value-keyed `faker` acceptance tests.

The plan's `people` fixture and base config `K` (a mask table `people`, `id` passthrough, and a
default `faker` rule on `first_name` and `city`, no `seed`) are built here once.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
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
        first_name={"deterministic": True, "namespace": "people.first_name"},
        city={"deterministic": True, "namespace": "people.city"},
    )
