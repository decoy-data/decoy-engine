"""The eligible-row recorder: who may write a mask, and what the `when:` gate records."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._when_gate import run_with_when_gate
from decoy_engine.execution.work_order.own_rows import OwnRowSelection, take_rows
from decoy_engine.generation.pool import PoolCache
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry

_BIG = 9007199254740993  # 2**53 + 1: not exact as a float64


def _ctx() -> StrategyContext:
    return StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=b"\x01" * 8,
        current_table="t",
        source_snapshot_columns={},
        own_rows=OwnRowSelection(),
    )


def _seed(when: str | None = None) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy="faker",
        provider="person_name",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(),
        coherent_with=(),
        when=when,
    )


class _Copy:
    """A handler that leaves every cell it is given unchanged (a faker copy)."""

    def run(self, df: pd.DataFrame, column: str, plan: Any, ctx: Any) -> tuple[pd.DataFrame, list]:
        return df, []


class _Fresh:
    def run(self, df: pd.DataFrame, column: str, plan: Any, ctx: Any) -> tuple[pd.DataFrame, list]:
        df[column] = [f"new{i}" for i in range(len(df))]
        return df, []


def _op(kind: str = "scalar", writes: tuple[str, ...] = ("a",), wildcard: bool = False) -> Any:
    return SimpleNamespace(kind=kind, table="t", writes=frozenset(writes), wildcard=wildcard)


def _rows(ctx: StrategyContext) -> dict[tuple[str, str], list[int]]:
    assert ctx.own_rows is not None
    return {k: np.flatnonzero(v).tolist() for k, v in ctx.own_rows.rows.items()}


def _scoped(op: Any = None, n_rows: int = 4) -> StrategyContext:
    ctx = _ctx()
    assert ctx.own_rows is not None
    ctx.own_rows.begin_node(op or _op(), n_rows)
    return ctx


def test_no_scope_means_no_write() -> None:
    ctx = _ctx()
    ctx.record_own_rows("a", np.array([0, 1]), 4)
    assert _rows(ctx) == {}


def test_an_fk_node_scope_means_no_write() -> None:
    ctx = _scoped(_op("fk"))
    ctx.record_own_rows("a", np.array([0, 1]), 4)
    assert _rows(ctx) == {}


def test_a_column_the_node_does_not_write_means_no_write() -> None:
    ctx = _scoped(_op(writes=("b",)))
    ctx.record_own_rows("a", np.array([0]), 4)
    assert _rows(ctx) == {}


def test_a_wildcard_node_may_record_any_column() -> None:
    ctx = _scoped(_op(writes=(), wildcard=True))
    ctx.record_own_rows("a", np.array([2]), 4)
    assert _rows(ctx) == {("t", "a"): [2]}


def test_a_frame_of_another_row_count_means_no_write() -> None:
    # An orphan remap runs the handler on a scratch frame shorter than the table.
    ctx = _scoped(n_rows=4)
    ctx.record_own_rows("a", np.array([0, 1]), 2)
    assert _rows(ctx) == {}


def test_the_key_uses_the_scope_table_not_the_context_table() -> None:
    ctx = _scoped()
    object.__setattr__(ctx, "current_table", "scratch")
    ctx.record_own_rows("a", np.array([1]), 4)
    assert _rows(ctx) == {("t", "a"): [1]}


def test_two_gated_calls_on_disjoint_rows_give_the_union() -> None:
    ctx = _scoped()
    ctx.record_own_rows("a", np.array([0]), 4)
    ctx.record_own_rows("a", np.array([3]), 4)
    assert _rows(ctx) == {("t", "a"): [0, 3]}


def test_a_gated_date_call_maps_its_positions_through_the_gate() -> None:
    from decoy_engine.execution._exact_int_sources import gated_context

    ctx = _scoped()
    gated = gated_context(ctx, "a", np.array([1, 3]), 4)
    gated.record_own_rows("a", np.array([1]), 2)  # frame row 1 of the 2-row gated frame
    assert _rows(ctx) == {("t", "a"): [3]}


def test_a_nested_child_records_nothing() -> None:
    ctx = _scoped()
    object.__setattr__(ctx, "nested_outer_column", "a")
    ctx.record_own_rows("a", np.array([0]), 4)
    assert _rows(ctx) == {}


def test_a_gated_faker_records_its_selected_rows() -> None:
    ctx = _scoped(n_rows=10)
    df = pd.DataFrame({"a": [f"s{i}" for i in range(10)], "g": ["skip"] * 3 + ["go"] * 7})
    run_with_when_gate(_Fresh(), df, "a", _seed("g == 'go'"), ctx)  # type: ignore[arg-type]
    assert _rows(ctx) == {("t", "a"): list(range(3, 10))}


def test_a_gate_with_no_selected_row_records_an_empty_mask() -> None:
    for strategy in ("faker", "date_shift"):
        ctx = _scoped()
        seed = dataclasses.replace(_seed("g == 'yes'"), strategy=strategy)
        df = pd.DataFrame({"a": ["x"] * 4, "g": ["no"] * 4})
        run_with_when_gate(_Copy(), df, "a", seed, ctx)  # type: ignore[arg-type]
        assert _rows(ctx) == {("t", "a"): []}, strategy


def test_a_gated_date_shift_leaves_the_rows_to_its_handler() -> None:
    ctx = _scoped()
    seed = dataclasses.replace(_seed("g == 'go'"), strategy="date_shift")
    df = pd.DataFrame({"a": ["x"] * 4, "g": ["go"] * 4})
    run_with_when_gate(_Copy(), df, "a", seed, ctx)  # type: ignore[arg-type]
    assert _rows(ctx) == {}


def test_a_gated_redact_never_calls_the_recorder(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any) -> None:
        raise AssertionError("recorder called for a non-row-level strategy")

    monkeypatch.setattr(OwnRowSelection, "record", refuse)
    ctx = _scoped()
    seed = dataclasses.replace(_seed("g == 'go'"), strategy="redact")
    for when in ("g == 'go'", "g == 'no'"):  # a match and an empty selection
        seed = dataclasses.replace(seed, when=when)
        df = pd.DataFrame({"a": ["x", "y"], "g": ["go", "go"]})
        run_with_when_gate(_Copy(), df, "a", seed, ctx)  # type: ignore[arg-type]


def test_take_rows_cuts_each_mask_with_its_tables_kept_rows() -> None:
    sel = {("t", "a"): np.array([True, False, True, True]), ("u", "b"): np.array([True, True])}
    cut = take_rows(sel, {"t": [0, 2, 3]})
    assert cut[("t", "a")].tolist() == [True, True, True]
    assert cut[("u", "b")].tolist() == [True, True]


def test_drop_rows_cuts_the_masks_with_the_quarantine_indices() -> None:
    from decoy_engine.execution.work_order.own_rows import drop_rows

    sel = {("t", "a"): np.array([True, True, False, True]), ("u", "b"): np.array([True, False])}
    cut = drop_rows(sel, {"t": {1}})
    assert cut[("t", "a")].tolist() == [True, False, True]
    assert cut[("u", "b")].tolist() == [True, False]  # a table nothing was removed from


def test_a_mask_of_the_wrong_length_is_refused_when_the_scope_closes() -> None:
    from decoy_engine.execution._errors import ExecutionError

    ctx = _scoped(n_rows=4)
    assert ctx.own_rows is not None
    ctx.own_rows.rows[("t", "a")] = np.zeros(3, dtype=bool)  # a producer that skipped record()
    with pytest.raises(ExecutionError):
        ctx.own_rows.end_node()


def test_positional_execution_result_still_fills_quarantine_access() -> None:
    from decoy_engine.execution._adapter import ExecutionResult

    result = ExecutionResult({}, (), 0.0, (), {}, {}, (), "token", own_row_selection={})  # type: ignore[arg-type]
    assert result.quarantine_access == "token"
