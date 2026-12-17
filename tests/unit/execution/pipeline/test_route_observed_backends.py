"""Chunked lanes report the backends the adapter observed, never a plan-derived guess (ROA E2).

Every lane that runs the pandas oracle carries the adapter's `full_frame_backends` block on each
chunk result. The legacy lane and the dispatcher's oracle fallback fold those per chunk. A column
that ran nothing in any chunk reports no executed backend.
"""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._operator_registry import Observed
from decoy_engine.execution.native import _chunked_evidence as ev
from decoy_engine.execution.pipeline import route_summary
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.pipeline.test_route_label import _CompiledStandIn

ROWS = support.ROWS


def _table() -> pa.Table:
    return pa.table(
        {
            "x": pa.array([f"v{i}" for i in range(ROWS)]),
            "r": pa.array([f"s{i}" for i in range(ROWS)]),
            "h": pa.array([f"u{i}@x.example" for i in range(ROWS)]),
            "n": pa.array(range(ROWS)),
        }
    )


def _job(tmp_path: Path, columns: list[dict[str, Any]]) -> tuple[dict[str, Any], pa.Table]:
    table = _table()
    return support.make_cfg(
        columns, path=support.write_source(table, tmp_path / "s.parquet")
    ), table


def _kernel_drew(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.generation.pool import _sampler

    stand_in = _CompiledStandIn()
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: stand_in)


def _backends(result: Any) -> dict[str, str | None]:
    columns = result.quality_metrics["chunked_route"]["columns"]
    return {c["column"]: c.get("executed_backend") for c in columns}


def _column(result: Any, name: str) -> dict[str, Any]:
    columns = result.quality_metrics["chunked_route"]["columns"]
    return next(c for c in columns if c["column"] == name)


def _ran(result: Any) -> dict[str, str]:
    return {c: b for c, b in _backends(result).items() if b is not None}


_FAKER = dict(support.faker_col("x"), provider="person_dob", pool_size=30)


def test_the_legacy_lane_reports_the_compiled_index_kernel_that_drew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kernel_drew(monkeypatch)
    cfg, table = _job(tmp_path, [_FAKER, support.redact_col("r"), support.pass_col("n")])
    result = support.run_legacy(cfg, table)
    assert result.quality_metrics["auto_chunk"]["lane"] == "legacy_oracle"
    assert _ran(result) == {"x": "rust_pool_select", "r": "pandas_oracle"}
    assert route_summary(result.quality_metrics).compiled_kernel_ran


def test_the_dispatcher_oracle_fallback_reports_each_column_by_what_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kernel_drew(monkeypatch)
    support.remove_companion(monkeypatch)
    # Without the companion the hash column declines the whole table to the oracle.
    columns = [_FAKER, support.hash_col("h"), support.redact_col("r"), support.pass_col("n")]
    cfg, table = _job(tmp_path, columns)
    result = support.run_default(cfg, table)
    evidence = result.quality_metrics["chunked_route"]
    assert evidence["native_admitted"] is False
    assert _ran(result) == {
        "x": "rust_pool_select",
        "h": "pandas_oracle",
        "r": "pandas_oracle",
    }
    assert route_summary(result.quality_metrics).compiled_kernel_ran


_ALL = (None, "pandas_oracle", "arrow_python", "rust_companion", "rust_pool_select")


def _fold(order: tuple[str | None, ...]) -> str | None:
    cols = [{} if b is None else {"executed_backend": b} for b in order]
    acc = dict(cols[0])
    for col in cols[1:]:
        ev.merge_executed_backend(acc, col)
    return acc.get("executed_backend")


@pytest.mark.parametrize("size", [1, 2, 3, 4])
def test_the_merge_is_order_independent_and_compiled_wins(size: int) -> None:
    for chosen in itertools.combinations(_ALL, size):
        results = {_fold(p) for p in itertools.permutations(chosen)}
        assert len(results) == 1, chosen
        (got,) = results
        seen = [b for b in chosen if b is not None]
        if any(b in ev.COMPILED_BACKENDS for b in seen):
            assert got in ev.COMPILED_BACKENDS
        elif not seen:
            assert got is None
        else:
            assert got in seen


def test_the_oracle_fills_only_an_empty_slot_and_an_absent_chunk_erases_nothing() -> None:
    assert _fold((None, "pandas_oracle")) == "pandas_oracle"
    assert _fold(("rust_pool_select", "pandas_oracle", None)) == "rust_pool_select"
    assert _fold(("arrow_python", "pandas_oracle")) == "arrow_python"
    assert _fold((None, None)) is None


def test_a_when_that_matches_no_row_in_any_chunk_reports_no_backend(tmp_path: Path) -> None:
    gated = dict(support.redact_col("x"), when="n > 1000")
    cfg, table = _job(tmp_path, [gated, support.redact_col("r"), support.pass_col("n")])
    result = support.run_legacy(cfg, table)
    assert "executed_backend" not in _column(result, "x")
    assert _ran(result) == {"r": "pandas_oracle"}
    gated_only = dict(support.redact_col("x"), when="n > 1000")
    cfg, table = _job(tmp_path, [gated_only, support.pass_col("r"), support.pass_col("n")])
    summary = route_summary(support.run_legacy(cfg, table).quality_metrics)
    assert not summary.compiled_kernel_ran
    assert summary.native_state is None


def test_evidence_for_a_column_off_the_native_route_needs_the_observed_backends() -> None:
    columns = (ev.ColumnPlan("x", "redact", "pandas_oracle"),)
    with pytest.raises(ValueError, match="observed"):
        ev.chunk_route_evidence(
            table="t",
            native_admitted=False,
            reroute_reason=None,
            columns=columns,
            elapsed_ms={},
            observed=None,
        )
    empty = ev.chunk_route_evidence(
        table="t",
        native_admitted=False,
        reroute_reason=None,
        columns=columns,
        elapsed_ms={},
        observed=ev.ObservedBackends.empty(),
    )
    assert "executed_backend" not in empty["columns"][0]


def test_the_reported_backend_is_the_completed_steps_not_the_plan() -> None:
    # A uuid draw plans `rust_pool_select` as a generic Faker but its step ran the hash kernel.
    # Vary the plan while the completed step stays fixed: the report must not move.
    for planned in ("rust_pool_select", "rust_companion", "arrow_python", "pandas_oracle"):
        columns = (ev.ColumnPlan("u", "faker", planned),)
        out = ev.chunk_route_evidence(
            table="t",
            native_admitted=True,
            reroute_reason=None,
            columns=columns,
            elapsed_ms={},
            observed=None,
            ran_backend={"u": Observed.dispatched("rust_companion", 1)},
        )
        assert out["columns"][0]["executed_backend"] == "rust_companion", planned


def test_a_native_column_no_step_observed_reports_no_backend_whatever_the_plan() -> None:
    for planned in ("rust_pool_select", "rust_companion", "arrow_python", "pandas_oracle"):
        out = ev.chunk_route_evidence(
            table="t",
            native_admitted=True,
            reroute_reason=None,
            columns=(ev.ColumnPlan("r", "redact", planned),),
            elapsed_ms={},
            observed=None,
        )
        assert "executed_backend" not in out["columns"][0], planned
