"""A gated joint_mask that selects no row leaves its secondary outputs unwritten.

The exact Arrow source of a nullable integer column stays valid until a handler really writes
rows into it, so a later deterministic Faker on that column keys the same as Faker alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution import PandasExecutionAdapter
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.test_sequential_run_kills import compile_job

pytestmark = pytest.mark.usefixtures("copy_on_write")

_BIG = 2**53 + 1
_N = 6


def _table() -> pa.Table:
    return pa.table(
        {
            "id": pa.array([f"P{i:04d}" for i in range(_N)]),
            "city": pa.array(["placeholder"] * _N),
            "population": pa.array([1, None, 3, _BIG, None, 5], type=pa.int64()),
        }
    )


def _joint(when: str) -> dict[str, Any]:
    return {
        "name": "city",
        "strategy": "joint_mask",
        "when": when,
        "provider_config": {
            "columns": ["city", "population"],
            "reference": "us_zip5_city_state",
            "key_by": "id",
            "mode": "gen",
        },
    }


_FAKER: dict[str, Any] = {
    "name": "population",
    "strategy": "faker",
    "provider": "person_email",
    "deterministic": True,
    "namespace": "pop_ns",
    "cardinality_mode": "reuse",
    "provider_config": {"pool_size": 64},
}


def _run(tmp_path: Path, columns: list[dict[str, Any]], route: str) -> pa.Table:
    table = _table()
    path = support.write_source(table, tmp_path / f"{support.TABLE}.parquet")
    cfg = support.make_cfg(columns, path=path)
    if route == "full_frame":
        return run_pipeline(
            cfg,
            sources={support.TABLE: table},
            engine_version="gated-secondary",
            execution_mode="full_frame",
        ).outputs[support.TABLE]
    plan, graph, ns, registry = compile_job(cfg)
    result = PandasExecutionAdapter().run_sequential(
        plan,
        lambda _t: table,
        config={},
        registry=registry,
        relationship_graph=graph,
        namespace_registry=ns,
    )
    return result.outputs[support.TABLE]


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_zero_match_gate_keeps_the_exact_source_for_a_later_faker(
    tmp_path: Path, route: str
) -> None:
    ident = {"name": "id", "strategy": "passthrough"}
    alone = _run(tmp_path, [ident, _FAKER], route)
    gated = _run(tmp_path, [ident, _joint("id == 'never'"), _FAKER], route)
    assert gated.column("population").to_pylist() == alone.column("population").to_pylist()


def test_a_gate_that_writes_rows_releases_the_stale_source(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from decoy_engine.execution._exact_int_sources import release_written_output

    ctx = SimpleNamespace(current_table="t", exact_int_sources={("t", "n"): 1, ("t", "m"): 2})
    release_written_output(ctx, "n")  # type: ignore[arg-type]
    assert ctx.exact_int_sources == {("t", "m"): 2}
