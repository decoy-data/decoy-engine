"""Own-row counts recorded where faker and date_shift run (the leakage scan reads them)."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._when_gate import run_with_when_gate
from decoy_engine.execution.work_order.own_rows import final_own_row_counts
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


def _plan(seed: ColumnSeed, column: str = "a") -> Any:
    table_seed = SimpleNamespace(per_column=[(column, seed)])
    return SimpleNamespace(seed_envelope=SimpleNamespace(per_table=[("t", table_seed)]))


def _counts(ctx: StrategyContext, seed: ColumnSeed, src: pa.Table, out: pa.Table, col: str = "a"):
    return final_own_row_counts(_plan(seed, col), ctx.own_row_selection, {"t": src}, {"t": out})


def test_faker_copies_on_selected_big_ints_are_counted_exactly() -> None:
    # Three int64 above 2**53 widen to one float64 value in pandas; the Arrow cells keep them
    # apart, and the `when:` selection leaves out the null row.
    ctx = _ctx()
    big = pa.array([_BIG, _BIG, _BIG, None], pa.int64())
    df = pd.DataFrame(
        {
            "a": pd.Series([_BIG, _BIG, _BIG, None], dtype=object),
            "g": pd.Series([_BIG, _BIG, _BIG, None], dtype=object),
        }
    )
    seed = _seed("g > 9007199254740992")
    run_with_when_gate(_Copy(), df, "a", seed, ctx)  # type: ignore[arg-type]
    table = pa.table({"a": big})
    assert _counts(ctx, seed, table, table)[("t", "a")] == (3, 3)


def test_predicate_false_rows_are_not_counted() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": [f"s{i}" for i in range(10)], "g": ["skip"] * 3 + ["go"] * 7})
    src = pa.table({"a": pa.array(list(df["a"]))})
    seed = _seed("g == 'go'")
    out_df, _ = run_with_when_gate(_Fresh(), df, "a", seed, ctx)  # type: ignore[arg-type]
    out = pa.table({"a": pa.array(list(out_df["a"]))})
    assert _counts(ctx, seed, src, out)[("t", "a")] == (7, 0)


def test_a_copied_faker_string_is_counted_before_any_f06_padding() -> None:
    ctx = _ctx()
    src = pa.table({"a": ["ab", "cd", "ef"]})
    seed = _seed()
    run_with_when_gate(_Copy(), pd.DataFrame({"a": ["ab", "cd", "ef"]}), "a", seed, ctx)  # type: ignore[arg-type]
    assert _counts(ctx, seed, src, src)[("t", "a")] == (3, 3)


def test_the_counts_follow_the_delivered_cells_not_the_handler_that_ran_first() -> None:
    # The handler masked every row, but a later writer put the source cells back.
    ctx = _ctx()
    src = pa.table({"a": ["ab", "cd", "ef"]})
    seed = _seed()
    run_with_when_gate(_Fresh(), pd.DataFrame({"a": ["ab", "cd", "ef"]}), "a", seed, ctx)  # type: ignore[arg-type]
    assert _counts(ctx, seed, src, src)[("t", "a")] == (3, 3)


def test_date_shift_compares_only_the_rows_the_handler_gave_a_shift() -> None:
    ctx = _ctx()
    seed = dataclasses.replace(_seed(), strategy="date_shift")
    ctx.record_own_rows("d", [0, 1, 2], 4)  # row 3 is a sentinel
    src = pa.table({"d": ["2020-01-02"] * 4})
    out = pa.table({"d": ["2020-01-02", "2020-01-09", "2020-02-01", "2020-01-02"]})
    assert _counts(ctx, seed, src, out, "d")[("t", "d")] == (3, 1)


def test_every_column_is_counted_even_when_no_row_is_selected() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": ["x", "y"], "g": ["no", "no"]})
    seed = _seed("g == 'yes'")
    run_with_when_gate(_Copy(), df, "a", seed, ctx)  # type: ignore[arg-type]
    src = pa.table({"a": ["x", "y"]})
    assert _counts(ctx, seed, src, src)[("t", "a")] == (0, 0)


def test_a_zero_row_frame_is_counted() -> None:
    ctx = _ctx()
    seed = _seed()
    run_with_when_gate(_Fresh(), pd.DataFrame({"a": pd.Series([], dtype=object)}), "a", seed, ctx)  # type: ignore[arg-type]
    empty = pa.table({"a": pa.array([], pa.string())})
    assert _counts(ctx, seed, empty, empty)[("t", "a")] == (0, 0)


def test_positional_execution_result_still_fills_quarantine_access() -> None:
    from decoy_engine.execution._adapter import ExecutionResult

    result = ExecutionResult({}, (), 0.0, (), {}, {}, (), "token")  # type: ignore[arg-type]
    assert result.quarantine_access == "token"


def test_a_failed_identity_read_leaves_the_column_without_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.execution.work_order import own_rows as _own_rows
    from decoy_engine.internal.cell_text import UnreadableCellError

    def boom(*_a: Any) -> Any:
        raise UnreadableCellError

    monkeypatch.setattr(_own_rows, "identity_facts", boom)
    src = pa.table({"a": ["x", "y"]})
    # the scan then fails the column as not checked
    assert ("t", "a") not in _counts(_ctx(), _seed(), src, src)


def test_only_faker_and_date_shift_columns_are_counted() -> None:
    src = pa.table({"a": ["x", "y"]})
    seed = dataclasses.replace(_seed(), strategy="hash")
    assert _counts(_ctx(), seed, src, src) == {}
