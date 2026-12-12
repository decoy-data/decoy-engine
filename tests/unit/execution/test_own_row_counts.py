"""Own-row counts recorded where faker and date_shift run (the leakage scan reads them)."""

from __future__ import annotations

import dataclasses
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._date_shift import _offsets
from decoy_engine.execution._when_gate import run_with_when_gate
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


def test_faker_copies_on_selected_big_ints_are_counted_exactly() -> None:
    # Three int64 above 2**53 widen to one float64 value in pandas; the exact Arrow source and
    # the `when:` selection keep them apart, and the null row is not selected.
    ctx = _ctx()
    exact = pa.chunked_array([pa.array([_BIG, _BIG, _BIG, None], pa.int64())])
    ctx.exact_int_sources[("t", "a")] = exact
    df = pd.DataFrame(
        {
            "a": pd.Series([_BIG, _BIG, _BIG, None], dtype=object),
            "g": pd.Series([_BIG, _BIG, _BIG, None], dtype=object),
        }
    )
    run_with_when_gate(_Copy(), df, "a", _seed("g > 9007199254740992"), ctx)  # type: ignore[arg-type]
    assert ctx.own_row_counts[("t", "a")] == [3, 3]


def test_predicate_false_rows_are_not_counted() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": [f"s{i}" for i in range(10)], "g": ["skip"] * 3 + ["go"] * 7})
    run_with_when_gate(_Fresh(), df, "a", _seed("g == 'go'"), ctx)  # type: ignore[arg-type]
    assert ctx.own_row_counts[("t", "a")] == [7, 0]


def test_a_copied_faker_string_is_counted_before_any_f06_padding() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": ["ab", "cd", "ef"]})
    run_with_when_gate(_Copy(), df, "a", _seed(), ctx)  # type: ignore[arg-type]
    assert ctx.own_row_counts[("t", "a")] == [3, 3]


def test_date_shift_offsets_record_eligible_and_unchanged_rows() -> None:
    ctx = _ctx()
    ctx.own_row_counts.clear()
    values = ["2020-01-02"] * 4
    # A one-day window starting at 0: every offset is 0, so no eligible row moves.
    _offsets(
        values,
        np.array([0, 1, 2]),
        None,
        ctx,
        "ns",
        0,
        1,
        column="d",
    )
    assert ctx.own_row_counts[("t", "d")] == [3, 3]


def test_every_column_books_an_entry_even_when_no_row_is_selected() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": ["x", "y"], "g": ["no", "no"]})
    run_with_when_gate(_Copy(), df, "a", _seed("g == 'yes'"), ctx)  # type: ignore[arg-type]
    assert ctx.own_row_counts[("t", "a")] == [0, 0]


def test_a_zero_row_frame_books_an_entry() -> None:
    ctx = _ctx()
    df = pd.DataFrame({"a": pd.Series([], dtype=object)})
    run_with_when_gate(_Fresh(), df, "a", _seed(), ctx)  # type: ignore[arg-type]
    assert ctx.own_row_counts[("t", "a")] == [0, 0]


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
    ctx = _ctx()
    df = pd.DataFrame({"a": ["x", "y"]})
    run_with_when_gate(_Copy(), df, "a", _seed(), ctx)  # type: ignore[arg-type]
    assert ("t", "a") not in ctx.own_row_counts  # the scan then fails it as not checked


def test_a_date_shift_exit_before_counting_leaves_the_column_without_counts() -> None:
    ctx = _ctx()
    seed = dataclasses.replace(_seed(), strategy="date_shift")
    df = pd.DataFrame({"d": ["2020-01-02", "2020-01-03"]})
    run_with_when_gate(_Copy(), df, "d", seed, ctx)  # type: ignore[arg-type]
    assert ("t", "d") not in ctx.own_row_counts
