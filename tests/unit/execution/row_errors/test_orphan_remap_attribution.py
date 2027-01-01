"""E6b: a REMAP orphan whose parent handler records a row error lands on the child row and the
child FK column it came from, never on a compact temporary position or the parent column name.

The orphans sit at child rows 1, 3 and 4, and the child has a sibling column that shares the
parent column's name, so a temporary position or a parent column name names the wrong cell.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._row_errors import RowError
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry

_REG = get_default_registry()
_NS = NamespaceRegistry(bindings=())
_SEED = (0xABCD).to_bytes(8, "big")
_BAD = "bad"


class _FailsOnBad:
    """Masks a column, and records a row error (keeping the raw cell) for a key that starts `bad`."""

    def run(self, df: pd.DataFrame, col: str, plan_slice: Any, ctx: Any) -> Any:
        values = []
        for i, v in enumerate(df[col].tolist()):
            if str(v).startswith(_BAD):
                ctx.row_errors.append(RowError(col, i, "mask_error", "cannot mask"))
                values.append(v)
            else:
                values.append("m_" + str(v))
        df[col] = values
        return df, []


def _seed() -> ColumnSeed:
    return ColumnSeed(
        namespace="cust",
        strategy="hash",
        provider="hash",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
    )


def _job() -> tuple[Any, RelationshipGraph, dict[str, pa.Table]]:
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=_SEED,
            per_table=(
                ("customers", TableSeed(per_column=(("pid", _seed()),), per_group=())),
                ("orders", TableSeed(per_column=(("cid", _seed()),), per_group=())),
            ),
        )
    )
    edge = RelationshipEdge(
        parent_table="customers",
        parent_columns=("pid",),
        child_table="orders",
        child_columns=("cid",),
        namespace="cust",
        orphan_policy=OrphanPolicy.REMAP,
    )
    sources = {
        "customers": pa.table({"pid": ["c1", "c2"]}),
        "orders": pa.table(
            {
                "cid": ["c1", "bad1", "c2", "c9", "bad2", "c1"],
                "pid": ["s0", "s1", "s2", "s3", "s4", "s5"],  # shares the parent column's name
            }
        ),
    }
    return plan, RelationshipGraph(edges=(edge,), ordering=()), sources


def _adapter() -> PandasExecutionAdapter:
    adapter = PandasExecutionAdapter()
    adapter._handlers["hash"] = _FailsOnBad()  # type: ignore[assignment]
    return adapter


def _kw(graph: RelationshipGraph) -> dict[str, Any]:
    return {"registry": _REG, "relationship_graph": graph, "namespace_registry": _NS}


def test_full_frame_attributes_each_failed_remap_to_its_child_row_and_key() -> None:
    plan, graph, sources = _job()
    result = _adapter().run(plan, sources, **_kw(graph))
    child = [(r.column, r.row_index) for r in result.row_errors if r.table == "orders"]
    assert child == [("cid", 1), ("cid", 4)]
    orders = result.outputs["orders"]
    assert (
        orders.column("cid").to_pylist()[1] is None and orders.column("cid").to_pylist()[4] is None
    )
    assert orders.column("cid").to_pylist()[3] == "m_c9"  # a good remap still installs
    assert orders.column("pid").to_pylist() == ["s0", "s1", "s2", "s3", "s4", "s5"]
    assert _BAD.encode() not in b"".join(
        c.to_pybytes() for col in orders.columns for ch in col.chunks for c in ch.buffers() if c
    )


def test_sequential_covered_quarantines_exactly_the_failed_child_rows(tmp_path: Path) -> None:
    plan, graph, sources = _job()
    published: dict[str, pa.Table] = {}
    qpath = tmp_path / "q.jsonl"
    result = _adapter().run_sequential(
        plan,
        lambda name: sources[name],
        config={},
        sink=lambda name, table: published.__setitem__(name, table),
        quarantine_config={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]},
        **_kw(graph),
    )
    assert [(r.column, r.row_index) for r in result.row_errors if r.table == "orders"] == [
        ("cid", 1),
        ("cid", 4),
    ]
    assert published["orders"].column("pid").to_pylist() == ["s0", "s2", "s3", "s5"]
    (orphans,) = [w for w in result.warnings if w.code == "orphan_fk"]
    # Three orphans, two of them set aside: the note says the rule ran, not that each got a key.
    assert orphans.detail["orphan_rows"] == 3
    assert orphans.detail["note"] == "the parent column's rule was applied to these orphan keys"
    entries = [json.loads(line) for line in qpath.read_text().splitlines()]
    assert [e["pid"] for e in entries if e["_source_table"] == "orders"] == ["s1", "s4"]
    assert all(e["cid"] is None for e in entries if e["_source_table"] == "orders")


def test_sequential_uncovered_refuses_before_publication() -> None:
    plan, graph, sources = _job()
    published: dict[str, pa.Table] = {}
    with pytest.raises(RowErrorsFailedError) as exc:
        _adapter().run_sequential(
            plan,
            lambda name: sources[name],
            config={},
            sink=lambda name, table: published.__setitem__(name, table),
            **_kw(graph),
        )
    assert [(r.table, r.column, r.row_index) for r in exc.value.records] == [
        ("orders", "cid", 1),
        ("orders", "cid", 4),
    ]
    assert "orders" not in published
