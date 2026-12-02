"""The partition's halves never write the same column (PER-COLUMN-ROUTING P21)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decoy_engine.execution import _runner, work_order
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from decoy_engine.execution.pipeline._column_partition import (
    ColumnPartition,
    group_drivers_into_python,
    partition_columns,
)

COLUMNS = [f"c{i}" for i in range(8)]


@st.composite
def _tables(draw: st.DrawFn) -> tuple[list[Any], dict[Any, Any], set[Any], dict[Any, list[Any]]]:
    n = draw(st.integers(1, 6))
    work, ops = [], {}
    for i in range(n):
        cols = draw(st.lists(st.sampled_from(COLUMNS), min_size=1, max_size=2, unique=True))
        extra = draw(st.lists(st.sampled_from(COLUMNS), max_size=2, unique=True))
        reads = draw(st.lists(st.sampled_from(COLUMNS), max_size=2, unique=True))
        node = SimpleNamespace(key=f"k{i}", columns=tuple(cols))
        work.append(node)
        ops[node.key] = SimpleNamespace(writes=frozenset(extra), masked_reads=frozenset(reads))
    python = set(draw(st.lists(st.sampled_from([w.key for w in work]), max_size=n)))
    edges: dict[Any, list[Any]] = {}
    for i in range(1, n):
        if draw(st.booleans()):
            edges[f"k{i}"] = [f"k{draw(st.integers(0, i - 1))}"]
    return work, ops, python, edges


def _written(ops: dict[Any, Any], nodes: tuple[Any, ...]) -> set[str]:
    return {c for n in nodes for c in (*n.columns, *ops[n.key].writes)}


@settings(max_examples=200, deadline=None)
@given(_tables())
def test_halves_never_write_one_column_and_cover_every_node(
    table: tuple[list[Any], dict[Any, Any], set[Any], dict[Any, list[Any]]],
) -> None:
    work, ops, python, edges = table
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_runner, "column_dependency_edges", lambda _work: edges)
        seed = ColumnPartition(
            "t", (), tuple(n for n in work if n.key in python), frozenset(), frozenset()
        )
        part = group_drivers_into_python(seed, work, ops)
    assert not _written(ops, part.native) & _written(ops, part.python)
    assert not part.native_targets & part.python_targets
    assert {n.key for n in part.native} | {n.key for n in part.python} == {w.key for w in work}
    assert {n.key for n in seed.python} <= {n.key for n in part.python}
    for dependent, drivers in edges.items():
        keys = {n.key for n in part.python}
        assert all((d in keys) == (dependent in keys) for d in drivers)


def test_a_shared_written_column_moves_both_writers_together() -> None:
    a = SimpleNamespace(key="a", columns=("x",))
    b = SimpleNamespace(key="b", columns=("y",))
    ops = {
        "a": SimpleNamespace(writes=frozenset({"z"}), masked_reads=frozenset()),
        "b": SimpleNamespace(writes=frozenset({"z"}), masked_reads=frozenset()),
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_runner, "column_dependency_edges", lambda _w: {})
        seed = ColumnPartition("t", (), (a,), frozenset(), frozenset())
        part = group_drivers_into_python(seed, [a, b], ops)
    assert [n.key for n in part.python] == ["a", "b"]
    assert part.native == ()


def test_a_masked_read_of_a_python_written_column_moves_the_reader() -> None:
    a = SimpleNamespace(key="a", columns=("x",))
    b = SimpleNamespace(key="b", columns=("y",))
    ops = {
        "a": SimpleNamespace(writes=frozenset(), masked_reads=frozenset({"y"})),
        "b": SimpleNamespace(writes=frozenset(), masked_reads=frozenset()),
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(_runner, "column_dependency_edges", lambda _w: {})
        seed = ColumnPartition("t", (), (b,), frozenset(), frozenset())
        part = group_drivers_into_python(seed, [a, b], ops)
    assert [n.key for n in part.python] == ["a", "b"]
    assert part.native == ()


def _partition_with(monkeypatch: pytest.MonkeyPatch, nodes: list[Any], ops: dict[Any, Any]) -> Any:
    monkeypatch.setattr(_runner, "build_work_list", lambda _plan, _registry: nodes)
    monkeypatch.setattr(_runner, "in_work_order", lambda _table, work: work)
    monkeypatch.setattr(_runner, "column_dependency_edges", lambda _w: {})
    monkeypatch.setattr(work_order, "resolve_operations", lambda _work, _graph: ops)
    return partition_columns(None, "t", lambda _n: True, registry=None, graph=None)


def test_a_non_scalar_node_declines_the_table(monkeypatch: pytest.MonkeyPatch) -> None:
    node = SimpleNamespace(key="a", columns=("x",), table="t", kind="composite")
    ops = {"a": SimpleNamespace(writes=frozenset(), masked_reads=frozenset(), wildcard=False)}
    got = _partition_with(monkeypatch, [node], ops)
    assert got.table_wide and got.code is RouteDeclineCode.NON_SCALAR_NODE


@pytest.mark.parametrize("field", ["wildcard", "reads_unknown"])
def test_a_node_with_unknown_writes_or_reads_declines_the_table(
    monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    node = SimpleNamespace(key="a", columns=("x",), table="t", kind="scalar")
    flags = {"wildcard": False, "reads_unknown": False, field: True}
    ops = {"a": SimpleNamespace(writes=frozenset(), masked_reads=frozenset(), **flags)}
    got = _partition_with(monkeypatch, [node], ops)
    assert got.table_wide and got.code is RouteDeclineCode.OTHER
