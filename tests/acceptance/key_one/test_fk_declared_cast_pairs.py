"""A REMAP key pair is judged over the types the tables are joined under, after the declared cast.

Plan compile already makes both endpoints of a relationship share one declared equality domain,
so through `run_pipeline` a declared pair is always an identical-type pair and is admitted. The
refusal over cast types is reachable only below the plan check, at the choke (a cast run whose
two declared domains differ), which the second half of this file drives.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PlanCompileError
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance._f06_support import INT64

CODE = "out_of_core_fk_key_dtype_unsupported"
MODES = ["sequential"]  # out_of_core refuses a declared cast before the join (cast_before_join)


def _key(name: str, *, declared: bool) -> dict[str, Any]:
    extra: dict[str, Any] = (
        {"logical_type": "integer", "parse_format": INT64, "error_policy": "null"}
        if declared
        else {}
    )
    return {"name": name, "strategy": "hash", "namespace": "k_ns", **extra}


def _run(
    root: Path,
    parent: pa.Array,
    child: pa.Array,
    mode: str,
    *,
    parent_declared: bool,
    child_declared: bool,
    writes: list[str],
) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    tables = {
        "parent": pa.table({"k": parent}),
        "child": pa.table({"row": [f"r{i}" for i in range(len(child))], "k_ref": child}),
    }
    for name, table in tables.items():
        pq.write_table(table, root / f"{name}.parquet")
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(root / f"{n}.parquet")}
            for n in tables
        },
        "tables": [
            {"name": "parent", "columns": [_key("k", declared=parent_declared)]},
            {
                "name": "child",
                "columns": [
                    {"name": "row", "strategy": "passthrough"},
                    _key("k_ref", declared=child_declared),
                ],
            },
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(root / f"{n}.out.parquet")}
            for n in tables
        },
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["k"]},
                "children": [{"table": "child", "columns": ["k_ref"]}],
                "orphan_policy": "remap",
                "namespace": "k_ns",
            }
        ],
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    published = root / "published"
    captured: dict[str, pa.Table] = {}
    if mode == "out_of_core":
        sources: dict[str, Any] = {n: LazySource(path=root / f"{n}.parquet") for n in tables}
        sink: Any = ParquetTransactionalSink(published)
    else:
        sources = dict(tables)

        def sink(name: str, table: pa.Table) -> None:
            writes.append(name)
            captured[name] = table

    result = run_pipeline(
        dump,
        sources=sources,
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode=mode,
        sink=sink,
    )
    child_out = (
        pq.read_table(published / "child.parquet")
        if mode == "out_of_core"
        else captured.get("child", result.outputs.get("child"))
    )
    if child_out is None:
        return {}
    return {r["row"]: r["k_ref"] for r in child_out.to_pylist()}


@pytest.mark.parametrize("mode", MODES)
def test_declared_cast_pair_admitted(tmp_path: Path, mode: str) -> None:
    """Both keys text declared integer: the orphan keeps its fake once the parent row exists."""
    child = pa.array(["5", "7"])
    kwargs: dict[str, Any] = {"parent_declared": True, "child_declared": True, "writes": []}
    orphan = _run(tmp_path / "a", pa.array(["0"]), child, mode, **kwargs)
    matched = _run(tmp_path / "b", pa.array(["0", "5", "7"]), child, mode, **kwargs)
    assert orphan and orphan == matched


# --- the choke judges the cast types, whatever the plan check let through ------------------------


def _cast_run(parent_scale: int, child_scale: int) -> tuple[Any, Any]:
    from decoy_engine.declared_casting import DeclaredCastRun
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
    from tests.acceptance._f06_support import validate

    def decimal(scale: int) -> dict[str, Any]:
        fmt = {"id": "decimal/plain/v1", "precision": 12, "scale": scale}
        return {"logical_type": "decimal", "parse_format": fmt, "error_policy": "null"}

    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            t: {"type": "file", "format": "csv", "has_header": True, "path": f"{t}.csv"}
            for t in ("parent", "child")
        },
        "tables": [
            {
                "name": "parent",
                "columns": [{"name": "k", "strategy": "passthrough", **decimal(parent_scale)}],
            },
            {
                "name": "child",
                "columns": [{"name": "k", "strategy": "passthrough", **decimal(child_scale)}],
            },
        ],
        "targets": {
            t: {"type": "file", "format": "csv", "path": f"{t}.out.csv"}
            for t in ("parent", "child")
        },
        "relationships": [],
        "namespaces": {},
    }
    block = compile_declared_casting_contract(validate(raw))
    return DeclaredCastRun(block), SimpleNamespace(declared_casting=block)


def _sequential(parent_scale: int, child_scale: int, writes: list[str]) -> None:
    from decoy_engine.execution import PandasExecutionAdapter
    from decoy_engine.execution._sequential import run_sequential
    from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.relationships import NamespaceRegistry
    from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph

    seed = ColumnSeed(
        namespace=None,
        strategy="passthrough",
        provider="passthrough",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(),
        coherent_with=(),
    )
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=(7).to_bytes(8, "big"),
            per_table=tuple(
                (t, TableSeed(per_column=(("k", seed),), per_group=())) for t in ("parent", "child")
            ),
        )
    )
    edge = RelationshipEdge("parent", ("k",), "child", ("k",), "ns", OrphanPolicy.REMAP)
    sources = {
        "parent": pa.table({"k": pa.array(["1.50"])}),
        "child": pa.table({"k": pa.array(["987654.321"])}),
    }
    cast_run, _ = _cast_run(parent_scale, child_scale)
    run_sequential(
        PandasExecutionAdapter(),
        plan,
        sources.__getitem__,
        config={},
        registry=get_default_registry(),
        relationship_graph=RelationshipGraph(edges=(edge,), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        sink=lambda table, out: writes.append(table),
        cast_run=cast_run,
    )


def test_the_choke_judges_the_cast_types_not_the_raw_ones() -> None:
    """Two text keys declared as decimals of different scales: raw text with text would pass, the
    cast decimal128(12, 2) with decimal128(12, 3) is not a pair, so the child never resolves."""
    writes: list[str] = []
    with pytest.raises(ExecutionError) as caught:
        _sequential(2, 3, writes)
    assert caught.value.code == CODE
    assert "987654" not in str(caught.value)
    assert "child" not in writes


def test_the_choke_admits_identical_declared_decimals() -> None:
    writes: list[str] = []
    _sequential(2, 2, writes)
    assert sorted(writes) == ["child", "parent"]


# --- a transform that replaces a composite key component: judged over the joined type ------------


def _derived_key_job(root: Path, derived_from: pa.Array, parent_k: pa.Array) -> dict[str, Any]:
    """Composite REMAP edge (k, j). The child declares only `n`; its transforms drop the text `k`
    and derive a new `k` from `n`, so the joined `k` is `n`'s type, not the source column's."""
    root.mkdir(parents=True, exist_ok=True)
    tables = {
        "parent": pa.table({"k": parent_k, "j": pa.array(["a"] * len(parent_k))}),
        "child": pa.table(
            {
                "n": derived_from,
                "k": pa.array(["text"] * len(derived_from)),
                "j": pa.array(["a"] * len(derived_from)),
            }
        ),
    }
    for name, table in tables.items():
        pq.write_table(table, root / f"{name}.parquet")
    key = {"strategy": "hash", "namespace": "k_ns"}
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(root / f"{n}.parquet")}
            for n in tables
        },
        "tables": [
            {
                "name": "parent",
                "columns": [
                    {"name": "k", **key},
                    {"name": "j", "strategy": "hash", "namespace": "j_ns"},
                ],
            },
            {
                "name": "child",
                "columns": [{"name": "n", "strategy": "passthrough"}],
                "transforms": [
                    {"op": "drop_column", "columns": ["k"]},
                    {"op": "derive", "column": "k", "expression": "n"},
                ],
            },
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(root / f"{n}.out.parquet")}
            for n in tables
        },
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["k", "j"]},
                "children": [{"table": "child", "columns": ["k", "j"]}],
                "orphan_policy": "remap",
                "namespace": "k_ns",
            }
        ],
    }
    return PipelineConfig.model_validate(config).model_dump()


def _run_derived(root: Path, mode: str, derived_from: pa.Array, parent_k: pa.Array) -> Path:
    config = _derived_key_job(root, derived_from, parent_k)
    published = root / "published"
    run_pipeline(
        config,
        sources={n: LazySource(path=root / f"{n}.parquet") for n in ("parent", "child")},
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode=mode,
        sink=ParquetTransactionalSink(published),
    )
    return published


@pytest.mark.parametrize("mode", ["sequential", "auto"])
def test_transform_replaced_composite_key_is_admitted(tmp_path: Path, mode: str) -> None:
    """Integer parent component, child `k` derived from an integer `n`: the joined pair is
    integer/integer, so the job runs. The source column it replaced was text."""
    published = _run_derived(
        tmp_path, mode, pa.array([5, 6], pa.int64()), pa.array([1, 2], pa.int64())
    )
    assert sorted(p.name for p in published.glob("*.parquet")) == [
        "child.parquet",
        "parent.parquet",
    ]


@pytest.mark.parametrize("mode", ["sequential", "auto"])
def test_transform_derived_int_key_under_a_text_parent_is_refused(
    tmp_path: Path, mode: str
) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _run_derived(tmp_path, mode, pa.array([5, 6], pa.int64()), pa.array(["a", "b"]))
    assert caught.value.code == "relationship_key_types_differ"
    assert not list((tmp_path / "published").glob("*.parquet"))
