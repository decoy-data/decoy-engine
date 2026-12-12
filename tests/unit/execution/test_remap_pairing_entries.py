"""REMAP refuses an undeclared key pair at every entry point, and judges every parent.

The proof both mints demand (`RemapPairing`) is the only rule: there is no early check. Each entry
here is called without `run_pipeline`, so only the choke applies, when the child table is joined.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter, ParquetTransactionalSink
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._sequential import run_sequential
from decoy_engine.execution.out_of_core import run_fk_out_of_core
from decoy_engine.execution.out_of_core._batch_join import ChildFkBatchJoiner
from decoy_engine.execution.out_of_core._multi_parent import resolve_incoming
from decoy_engine.execution.out_of_core._relation import _column_seed
from decoy_engine.execution.out_of_core._stream_join import StreamFkJoiner
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import NamespaceRegistry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution.test_out_of_core_batch_join import _relation_for

CODE = "out_of_core_fk_key_dtype_unsupported"
_SEED = (0xABCD).to_bytes(8, "big")
_REG = get_default_registry()
_NS = NamespaceRegistry(bindings=())

PAIRS: dict[str, tuple[pa.Array, pa.Array]] = {
    "bool/int": (pa.array([False]), pa.array([987654321], pa.int64())),
    "int/bool": (pa.array([0], pa.int64()), pa.array([True])),
    "int/float": (pa.array([0], pa.int64()), pa.array([987654.5])),
    "float/int": (pa.array([0.5]), pa.array([987654321], pa.int64())),
    "decimal/int": (
        pa.array([Decimal("1.50")], pa.decimal128(10, 2)),
        pa.array([987654321], pa.int64()),
    ),
    "int/decimal": (
        pa.array([0], pa.int64()),
        pa.array([Decimal("9876.54")], pa.decimal128(10, 2)),
    ),
}


def _col(strategy: str = "passthrough", namespace: str | None = None) -> ColumnSeed:
    return ColumnSeed(
        namespace=namespace,
        strategy=strategy,
        provider=strategy,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=namespace is not None,
        provider_config=(),
        coherent_with=(),
    )


def _plan(seed: ColumnSeed, tables: dict[str, str]) -> Any:
    return SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=_SEED,
            per_table=tuple(
                (t, TableSeed(per_column=((c, seed),), per_group=())) for t, c in tables.items()
            ),
        )
    )


def _edge(parent: str = "customers", policy: OrphanPolicy = OrphanPolicy.REMAP) -> RelationshipEdge:
    return RelationshipEdge(parent, ("k",), "orders", ("k",), "ns", policy)


def _job(pair: str) -> tuple[Any, RelationshipGraph, dict[str, pa.Table]]:
    parent, child = PAIRS[pair]
    plan = _plan(_col(), {"customers": "k", "orders": "k"})
    graph = RelationshipGraph(edges=(_edge(),), ordering=())
    return plan, graph, {"customers": pa.table({"k": parent}), "orders": pa.table({"k": child})}


def _assert_value_free(exc: ExecutionError) -> None:
    assert exc.code == CODE
    assert "987654" not in str(exc) and "9876.54" not in str(exc)


def _adapter_run(pair: str, tmp_path: Path) -> list[str]:
    plan, graph, sources = _job(pair)
    PandasExecutionAdapter().run(
        plan, sources, registry=_REG, relationship_graph=graph, namespace_registry=_NS
    )
    return []


def _adapter_run_sequential(pair: str, tmp_path: Path) -> list[str]:
    plan, graph, sources = _job(pair)
    writes: list[str] = []
    try:
        PandasExecutionAdapter().run_sequential(
            plan,
            sources.__getitem__,
            config={},
            registry=_REG,
            relationship_graph=graph,
            namespace_registry=_NS,
            sink=lambda table, out: writes.append(table),
        )
    finally:
        assert "orders" not in writes  # the choke refuses when the child resolves
    return writes


def _module_run_sequential(pair: str, tmp_path: Path) -> list[str]:
    plan, graph, sources = _job(pair)
    writes: list[str] = []
    try:
        run_sequential(
            PandasExecutionAdapter(),
            plan,
            sources.__getitem__,
            config={},
            registry=_REG,
            relationship_graph=graph,
            namespace_registry=_NS,
            sink=lambda table, out: writes.append(table),
        )
    finally:
        # The choke refuses when the child resolves, so the child is never written.
        assert "orders" not in writes
    return writes


def _run_ooc(pair: str, tmp_path: Path) -> list[str]:
    plan, graph, sources = _job(pair)
    out = tmp_path / "out"
    try:
        run_fk_out_of_core(
            plan,
            sources,
            registry=_REG,
            relationship_graph=graph,
            config={},
            key_provider=THROWAWAY_KEY_PROVIDER,
            sink=ParquetTransactionalSink(out),
            batch_rows=4,
        )
    finally:
        assert not list(out.rglob("*.parquet"))
    return []


def _joiner(kind: type, pair: str, tmp_path: Path) -> list[str]:
    plan, graph, sources = _job(pair)
    edge = graph.edges[0]
    parent, child = sources["customers"], sources["orders"]
    # The relation is built over the parent's own (judged) types: the refusal is the joiner's.
    relation = _relation_for(plan, edge, parent, tmp_path / "rel")
    kind(
        edge=edge,
        parent_relation=relation,
        child_key_types=(child.schema.field("k").type,),
        temp_dir=tmp_path / "j",
        remap_seeds=(_column_seed(plan, "customers", "k"),),
        job_seed=_SEED,
    )
    return []


ENTRIES = {
    "adapter.run": _adapter_run,
    "adapter.run_sequential": _adapter_run_sequential,
    "module.run_sequential": _module_run_sequential,
    "run_fk_out_of_core": _run_ooc,
    "batch_joiner": lambda pair, tmp: _joiner(ChildFkBatchJoiner, pair, tmp),
    "stream_joiner": lambda pair, tmp: _joiner(StreamFkJoiner, pair, tmp),
}


@pytest.mark.parametrize("pair", list(PAIRS))
@pytest.mark.parametrize("entry", list(ENTRIES))
def test_refused_pair_every_entry(entry: str, pair: str, tmp_path: Path) -> None:
    with pytest.raises(ExecutionError) as caught:
        ENTRIES[entry](pair, tmp_path)
    _assert_value_free(caught.value)


def test_choke_admits_a_declared_pair_over_the_loaded_tables(tmp_path: Path) -> None:
    """An admitted pair must run: the choke's types come from the loaded tables
    (`ctx.source_schemas`)."""
    plan = _plan(_col(), {"customers": "k", "orders": "k"})
    graph = RelationshipGraph(edges=(_edge(),), ordering=())
    sources = {
        "customers": pa.table({"k": pa.array([1, 2], pa.int32())}),
        "orders": pa.table({"k": pa.array([1, 9], pa.int64())}),
    }
    writes: list[str] = []
    run_sequential(
        PandasExecutionAdapter(),
        plan,
        sources.__getitem__,
        config={},
        registry=_REG,
        relationship_graph=graph,
        namespace_registry=_NS,
        sink=lambda table, out: writes.append(table),
    )
    assert sorted(writes) == ["customers", "orders"]


def _counting_loader(sources: dict[str, pa.Table]) -> tuple[Any, list[str]]:
    loads: list[str] = []

    def load(table: str) -> pa.Table:
        loads.append(table)
        return sources[table]

    return load, loads


def _run_one_shot(entry: str) -> list[str]:
    """An admitted int/int REMAP job whose loader hands each table out once, and counts."""
    plan = _plan(_col(), {"customers": "k", "orders": "k"})
    graph = RelationshipGraph(edges=(_edge(),), ordering=())
    sources = {
        "customers": pa.table({"k": pa.array([1, 2], pa.int64())}),
        "orders": pa.table({"k": pa.array([1, 9], pa.int64())}),
    }
    load, loads = _counting_loader(sources)
    written: list[str] = []
    kwargs: dict[str, Any] = {
        "config": {},
        "registry": _REG,
        "relationship_graph": graph,
        "namespace_registry": _NS,
        "sink": lambda table, out: written.append(table),
    }
    if entry == "adapter.run_sequential":
        PandasExecutionAdapter().run_sequential(plan, load, **kwargs)
    else:
        run_sequential(PandasExecutionAdapter(), plan, load, **kwargs)
    assert sorted(written) == ["customers", "orders"]
    return loads


@pytest.mark.parametrize("entry", ["adapter.run_sequential", "module.run_sequential"])
def test_run_sequential_reads_each_table_once(entry: str) -> None:
    """The loader contract is one call per table: a one-shot loader must not be read twice."""
    assert sorted(_run_one_shot(entry)) == ["customers", "orders"]


# --- multi-parent: every parent is judged, in either order ---------------------------------------


def _multi_edges(order: str) -> tuple[RelationshipEdge, ...]:
    edges = {"A": _edge("A"), "B": _edge("B")}
    return tuple(edges[c] for c in order)


def _multi_sources() -> dict[str, pa.Table]:
    return {
        "A": pa.table({"k": pa.array([5], pa.int64())}),
        "B": pa.table({"k": pa.array([True])}),
        "orders": pa.table({"k": pa.array([1], pa.int64())}),
    }


def _multi_plan() -> Any:
    return _plan(_col("hash", "ns"), {"A": "k", "B": "k", "orders": "k"})


def _multi_adapter_run(order: str, tmp_path: Path) -> None:
    PandasExecutionAdapter().run(
        _multi_plan(),
        _multi_sources(),
        registry=_REG,
        relationship_graph=RelationshipGraph(edges=_multi_edges(order), ordering=()),
        namespace_registry=_NS,
    )


def _multi_module_run_sequential(order: str, tmp_path: Path) -> None:
    sources = _multi_sources()
    run_sequential(
        PandasExecutionAdapter(),
        _multi_plan(),
        sources.__getitem__,
        config={},
        registry=_REG,
        relationship_graph=RelationshipGraph(edges=_multi_edges(order), ordering=()),
        namespace_registry=_NS,
        sink=lambda table, out: None,
    )


def _multi_joiners(kind: type) -> Any:
    def run(order: str, tmp_path: Path) -> None:
        plan, sources = _multi_plan(), _multi_sources()
        edges = _multi_edges(order)
        relations = {
            e: _relation_for(plan, e, sources[e.parent_table], tmp_path / f"rel_{e.parent_table}")
            for e in edges
        }
        (first,) = resolve_incoming(
            edges, relations, temp_dir=tmp_path / "merge", memory_limit=None
        )
        kind(
            edge=first,
            parent_relation=relations[first],
            child_key_types=(pa.int64(),),
            temp_dir=tmp_path / "j",
            remap_seeds=(_column_seed(plan, first.parent_table, "k"),),
            job_seed=_SEED,
        )

    return run


MULTI_ROUTES = {
    "adapter.run": _multi_adapter_run,
    "module.run_sequential": _multi_module_run_sequential,
    "batch_joiner": _multi_joiners(ChildFkBatchJoiner),
    "stream_joiner": _multi_joiners(StreamFkJoiner),
}


@pytest.mark.parametrize("order", ["AB", "BA"])
@pytest.mark.parametrize("route", list(MULTI_ROUTES))
def test_multi_parent_judges_every_parent(route: str, order: str, tmp_path: Path) -> None:
    """A child `1` under an int parent and a bool parent holding `True` must not match the bool
    parent: the refusal comes whichever parent is first."""
    with pytest.raises(ExecutionError) as caught:
        MULTI_ROUTES[route](order, tmp_path)
    assert caught.value.code == CODE
