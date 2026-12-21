"""E6b: a composite REMAP orphan keeps every failed component, each on its own child column.

The parent handler fails the `a` component on keys starting `bad` (mask_error) and the `b`
component on keys starting `worse` (format_error). A key tuple with any failed component is never
installed, and the job refuses unless every trigger of every component is covered.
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
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_resolve import resolve_fk_keys
from decoy_engine.execution._row_errors import RowError, translate_row_errors
from decoy_engine.plan._types import ColumnSeed, GroupSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry

_REG = get_default_registry()
_NS = NamespaceRegistry(bindings=())
_SEED = (0xABCD).to_bytes(8, "big")
_RULES = {"a": ("bad", "mask_error"), "b": ("worse", "format_error")}


class _FailsByComponent:
    """Masks a column; a key with the component's bad prefix records its trigger and keeps the cell."""

    def run(self, df: pd.DataFrame, col: str, plan_slice: Any, ctx: Any) -> Any:
        prefix, trigger = _RULES[col]
        values = []
        for i, v in enumerate(df[col].tolist()):
            if str(v).startswith(prefix):
                ctx.row_errors.append(RowError(col, i, trigger, "cannot mask"))
                values.append(v)
            else:
                values.append("m_" + str(v))
        df[col] = values
        return df, []


def _seed() -> ColumnSeed:
    return ColumnSeed(
        namespace="enr",
        strategy="hash",
        provider="hash",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
    )


def _edge() -> RelationshipEdge:
    return RelationshipEdge(
        parent_table="enr",
        parent_columns=("a", "b"),
        child_table="claims",
        child_columns=("a", "b"),
        namespace="enr",
        orphan_policy=OrphanPolicy.REMAP,
    )


def _job(rows: list[tuple[str, str]]) -> tuple[Any, RelationshipGraph, dict[str, pa.Table]]:
    group = GroupSeed(namespace="enr", coherent_columns=("a", "b"))
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=_SEED,
            per_table=(
                ("enr", TableSeed(per_column=(("a", _seed()), ("b", _seed())), per_group=())),
                ("claims", TableSeed(per_column=(), per_group=(("a__b", group),))),
            ),
        )
    )
    sources = {
        "enr": pa.table({"a": ["a1"], "b": ["b1"]}),
        "claims": pa.table(
            {
                "a": [a for a, _ in rows],
                "b": [b for _, b in rows],
                "tag": [f"t{i}" for i in range(len(rows))],
            }
        ),
    }
    return plan, RelationshipGraph(edges=(_edge(),), ordering=()), sources


def _adapter() -> PandasExecutionAdapter:
    adapter = PandasExecutionAdapter()
    adapter._handlers["hash"] = _FailsByComponent()  # type: ignore[assignment]
    return adapter


def _kw(graph: RelationshipGraph) -> dict[str, Any]:
    return {"registry": _REG, "relationship_graph": graph, "namespace_registry": _NS}


_ROWS = [
    ("a1", "b1"),  # a parent key
    ("a9", "worse1"),  # orphan, second component fails
    ("bad1", "b9"),  # orphan, first component fails
    ("bad2", "worse2"),  # orphan, both fail, with different triggers
    ("a8", "b8"),  # orphan, mints
]
_EXPECTED = {
    1: [("b", "format_error")],
    2: [("a", "mask_error")],
    3: [("a", "mask_error"), ("b", "format_error")],
}


def _errors_by_row(result: Any) -> dict[int, list[tuple[str, str]]]:
    by_row: dict[int, list[tuple[str, str]]] = {}
    for r in result.row_errors:
        if r.table == "claims":
            by_row.setdefault(r.row_index, []).append((r.column, r.trigger))
    return by_row


def _sequential(
    adapter: PandasExecutionAdapter,
    plan: Any,
    graph: RelationshipGraph,
    sources: dict[str, pa.Table],
    published: dict[str, pa.Table],
    triggers: list[str],
    qpath: Path,
) -> Any:
    return adapter.run_sequential(
        plan,
        lambda name: sources[name],
        config={},
        sink=lambda name, table: published.__setitem__(name, table),
        quarantine_config={"enabled": True, "output_path": str(qpath), "triggers": triggers},
        **_kw(graph),
    )


def test_every_failed_component_lands_on_its_own_child_column() -> None:
    plan, graph, sources = _job(_ROWS)
    result = _adapter().run(plan, sources, **_kw(graph))
    assert _errors_by_row(result) == _EXPECTED
    claims = result.outputs["claims"]
    assert claims.column("a").to_pylist() == ["m_a1", None, None, None, "m_a8"]
    assert claims.column("b").to_pylist() == ["m_b1", None, None, None, "m_b8"]
    assert claims.column("tag").to_pylist() == ["t0", "t1", "t2", "t3", "t4"]
    raw = b"".join(
        c.to_pybytes() for col in claims.columns for ch in col.chunks for c in ch.buffers() if c
    )
    assert b"bad" not in raw and b"worse" not in raw


def test_sequential_covered_quarantines_each_failed_key(tmp_path: Path) -> None:
    plan, graph, sources = _job(_ROWS)
    published: dict[str, pa.Table] = {}
    qpath = tmp_path / "q.jsonl"
    result = _sequential(
        _adapter(), plan, graph, sources, published, ["mask_error", "format_error"], qpath
    )
    assert _errors_by_row(result) == _EXPECTED
    assert published["claims"].column("tag").to_pylist() == ["t0", "t4"]
    entries = [json.loads(line) for line in qpath.read_text().splitlines()]
    assert sorted(e["tag"] for e in entries if e["_source_table"] == "claims") == ["t1", "t2", "t3"]


def test_sequential_refuses_when_the_second_component_trigger_is_uncovered(tmp_path: Path) -> None:
    # Row 1 fails `a` (mask_error, covered) and `b` (format_error, not covered).
    plan, graph, sources = _job([("a1", "b1"), ("bad2", "worse2")])
    published: dict[str, pa.Table] = {}
    with pytest.raises(RowErrorsFailedError) as exc:
        _sequential(
            _adapter(), plan, graph, sources, published, ["mask_error"], tmp_path / "q.jsonl"
        )
    assert ("claims", "b", 1, "format_error") in [
        (r.table, r.column, r.row_index, r.trigger) for r in exc.value.records
    ]
    assert "claims" not in published


def test_remap_error_outside_the_orphan_keys_refuses_with_its_own_code() -> None:
    stray = [RowError("b", 5, "mask_error", "r")]
    with pytest.raises(ExecutionError) as exc:
        resolve_fk_keys(
            [("x", "y")],
            {},
            _edge(),
            remap_fn=lambda keys: [("m", "n")] * len(keys),
            remap_errors=stray,
        )
    assert exc.value.code == "orphan_remap_row_error_unmappable"


def test_translate_row_errors_maps_positions_and_refuses_what_it_cannot_place() -> None:
    errs = [RowError("c", 0, "t", "r"), RowError("c", 2, "t", "r")]
    assert [e.row_index for e in translate_row_errors(errs, [7, 8, 9], ValueError)] == [7, 9]
    for bad in (3, -1):
        with pytest.raises(ValueError):
            translate_row_errors([RowError("c", bad, "t", "r")], [7, 8, 9], ValueError)
