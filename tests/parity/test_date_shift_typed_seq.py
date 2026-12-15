"""DATE-SHIFT-TYPED T2: a typed `date32` `date_shift` column runs native on the sequential route.

The compiled index kernel is replaced by `ReferenceDateShiftKernel`, which computes the same keyed
draw in Python, so the native output must equal the pandas path (the same run with the kernel
hidden) and no companion is needed. A job with a foreign key is what makes the route sequential.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons, run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._sequential_native import SeqNativeRun
from decoy_engine.execution._sequential_native_ops import SEQ_DATE_SHIFT_DISPOSITION_KEY
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.io import SourceDateUnrepresentableError
from decoy_engine.plan._types import PlanColumnShape
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests.native._chunked_entry_support import key_provider
from tests.parity._d2b_shapes import graph, make_plan, table_seed
from tests.parity._d2c_date_shift_data import (
    ReferenceDateShiftKernel,
    date_shift_seed,
    hide_date_shift,
    install_date_shift,
)
from tests.unit.strategies.test_date_shift_typed import DATES, NS, _file_source

DATE = ColumnShape.DATE
NATIVE = "rust_companion"
PYTHON = "python_scalar"
SENTINEL = "2024-02-03"
YEAR_10000_DAY = 2_932_897


def _job(
    directory: Path, typ: pa.DataType | None = None, **config: Any
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """parent(id, d) -> child(ref, d): each table holds a typed date column `d`, and the foreign key
    hashes `id` and `ref` under one namespace so the job takes the sequential route."""
    refs = [f"r{i}" for i in range(len(DATES))]
    cells = pa.array(DATES, typ or pa.date32())
    tables = {
        "parent": pa.table({"id": pa.array(refs), "d": cells}),
        "t": pa.table({"ref": pa.array(refs), "d": cells}),
    }
    date_col = {
        "name": "d",
        "strategy": "date_shift",
        "namespace": NS,
        "provider_config": {"min_days": -30, "max_days": 30, **config},
    }
    key = "ns_fk"
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": {n: _file_source(directory, t, n) for n, t in tables.items()},
        "targets": {n: {"type": "file", "format": "csv", "path": f"/dev/null.{n}"} for n in tables},
        "tables": [
            {
                "name": "parent",
                "columns": [{"name": "id", "strategy": "hash", "namespace": key}, date_col],
            },
            {
                "name": "t",
                "columns": [{"name": "ref", "strategy": "hash", "namespace": key}, date_col],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "t", "columns": ["ref"]}],
                "orphan_policy": "preserve",
                "namespace": key,
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), tables


def _run(config: dict[str, Any], tables: dict[str, pa.Table]) -> Any:
    return run_pipeline(
        config,
        tables,
        engine_version="t2",
        execution_mode="sequential",
        key_provider=key_provider(),
    )


def _reasons(result: Any) -> list[str | None]:
    """Each entry's decline reason: None means the column was admitted native. The sequential
    lane observes no backend, so no entry carries one."""
    entries = result.quality_metrics[SEQ_DATE_SHIFT_DISPOSITION_KEY]
    assert all("executed_backend" not in e for e in entries)
    return [e.get("reason") for e in entries]


def _both(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, Any], tables: dict[str, pa.Table]
) -> tuple[Any, Any, ReferenceDateShiftKernel]:
    """The native run (reference kernel) and the pandas run (kernel hidden) of one job."""
    kernel = install_date_shift(monkeypatch, ReferenceDateShiftKernel())
    native = _run(config, tables)
    hide_date_shift(monkeypatch)
    return native, _run(config, tables), kernel


def test_a_date32_column_runs_native_and_equals_the_pandas_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: keeping `shape is None` on the seam (the evidence reports python_scalar)."""
    config, tables = _job(tmp_path)
    native, python, kernel = _both(monkeypatch, config, tables)
    assert _reasons(native) == [None] * 2
    assert _reasons(python)[0] is not None
    assert kernel.calls
    for name, table in tables.items():
        got = native.outputs[name].column("d")
        assert got.type == pa.date32()
        assert got.equals(python.outputs[name].column("d"))
        assert got.to_pylist() != table.column("d").to_pylist()


def test_the_foreign_key_columns_are_unchanged_by_the_typed_column(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A typed date_shift column in the parent and the child leaves the hashed keys as they were."""
    config, tables = _job(tmp_path)
    native, python, _ = _both(monkeypatch, config, tables)
    assert native.outputs["parent"].column("id").equals(python.outputs["parent"].column("id"))
    assert native.outputs["t"].column("ref").equals(python.outputs["t"].column("ref"))
    assert native.outputs["t"].column("ref").to_pylist() == (
        native.outputs["parent"].column("id").to_pylist()
    )


def test_sentinel_dates_stay_and_are_counted_like_the_pandas_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, tables = _job(tmp_path, preserve_values=[SENTINEL])
    native, python, _ = _both(monkeypatch, config, tables)
    assert _reasons(native) == [None] * 2
    kept = [i for i, d in enumerate(DATES) if d == dt.date.fromisoformat(SENTINEL)]
    assert kept
    for name in tables:
        got = native.outputs[name].column("d")
        assert got.equals(python.outputs[name].column("d"))
        assert all(got[i].as_py() == DATES[i] for i in kept)
    assert native.quality_metrics.get("date_preserve") == python.quality_metrics.get(
        "date_preserve"
    )
    assert native.quality_metrics["date_preserve"]
    entries = native.quality_metrics[SEQ_DATE_SHIFT_DISPOSITION_KEY]
    assert [e["preserved_rows"] for e in entries] == [len(kept)] * 2


def test_a_date64_column_declines_with_the_typed_code_and_runs_pandas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kills: the config gate skipping the resident check."""
    config, tables = _job(tmp_path, pa.date64())
    native, python, kernel = _both(monkeypatch, config, tables)
    reasons_ = [reason or "" for reason in _reasons(native)]
    assert all(r.startswith("date_shift_typed_type_not_native:d:date64") for r in reasons_)
    assert not kernel.calls
    assert native.outputs["t"].column("d").equals(python.outputs["t"].column("d"))


def test_a_year_10000_source_is_refused_at_the_door_before_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: the native typed route does not bypass the source-date door."""
    config, tables = _job(tmp_path)
    far = pa.array([YEAR_10000_DAY, 19000, 19001, 19002, 19003], pa.int32()).cast(pa.date32())
    tables["t"] = tables["t"].set_column(1, "d", far)
    install_date_shift(monkeypatch, ReferenceDateShiftKernel())
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        _run(config, tables)
    assert caught.value.code == reasons.runtime.SOURCE_DATE_UNREPRESENTABLE
    assert "10000" not in str(caught.value) and str(YEAR_10000_DAY) not in str(caught.value)


def _seq_ctx(seed: Any, *, native: bool) -> tuple[StrategyContext, SeqNativeRun | None]:
    plan = make_plan({"t": table_seed({"d": seed})})
    plan.column_shapes = (PlanColumnShape("t", "d", DATE),)
    run = SeqNativeRun()
    run.prepare_table(plan, "t", pa.schema([pa.field("d", pa.date32())]), graph())
    ctx = StrategyContext(
        registry=None,  # type: ignore[arg-type]
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=(0x42).to_bytes(8, "big"),
        column_shapes={("t", "d"): DATE},
    )
    object.__setattr__(ctx, "current_table", "t")
    if native:
        object.__setattr__(ctx, "seq_native", run)
    return ctx, run if native else None


def _handler(cells: list[Any], *, native: bool) -> tuple[list[Any], StrategyContext, Any]:
    seed = date_shift_seed(date_format=None, extra=(("preserve_values", ["1999-12-31"]),))
    ctx, run = _seq_ctx(seed, native=native)
    frame = pd.DataFrame({"d": pd.Series(cells, dtype=object)})
    out, _ = DateShiftStrategyHandler().run(frame, "d", seed, ctx)
    return list(out["d"]), ctx, None if run is None else run._decisions[("t", "d")]


@pytest.mark.parametrize("bad", ["x", "QZXV-9", 10957], ids=["text", "marker", "integer"])
def test_a_cell_that_is_not_a_date_keeps_its_value_and_is_one_row_error(
    bad: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Kills: pinning the object column to date32 (drift abort), returning no error positions,
    returning the list without the source cell back, and converting an object column (10957 is
    read as 2000-01-01 by Arrow)."""
    install_date_shift(monkeypatch, ReferenceDateShiftKernel())
    cells = [dt.date(2020, 5, 1), dt.date(1999, 12, 31), bad, None]
    caplog.set_level("DEBUG")
    out, ctx, decision = _handler(cells, native=True)
    expected, oracle_ctx, _ = _handler(cells, native=False)

    assert out[0] == expected[0] and out[0] != cells[0]
    assert out[1] == dt.date(1999, 12, 31)
    assert out[2] == bad and out[3] is None
    assert [e.row_index for e in ctx.row_errors] == [2]
    assert [e.trigger for e in ctx.row_errors] == ["format_error"]
    assert [e.row_index for e in oracle_ctx.row_errors] == [2]
    assert decision.native and decision.native_calls >= 1
    assert decision.preserved_rows == 1
    seen = f"{ctx.row_errors!r} {ctx.row_errors} {decision.reason} {caplog.text}"
    assert len(str(bad)) < 3 or str(bad) not in seen


def test_a_sentinel_datetime_keeps_its_time_of_day(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kills: building the typed output from the date32 array, which turns a datetime on a
    sentinel day into a date."""
    install_date_shift(monkeypatch, ReferenceDateShiftKernel())
    cells = [dt.datetime(1999, 12, 31, 14, 30), dt.date(2020, 5, 1)]
    out, _, _ = _handler(cells, native=True)
    expected, _, _ = _handler(cells, native=False)
    assert out == expected
    assert out[0] == dt.datetime(1999, 12, 31, 14, 30)


def test_an_integer_cell_beside_a_missing_value_stays_exact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kills: turning pd.NA into None, which makes pandas infer float64 and round 2**53 + 1."""
    install_date_shift(monkeypatch, ReferenceDateShiftKernel())
    cells = [2**53 + 1, pd.NA]
    out, _, _ = _handler(cells, native=True)
    expected, _, _ = _handler(cells, native=False)
    assert int(out[0]) == int(expected[0]) == 2**53 + 1
    assert out[1] is pd.NA and expected[1] is pd.NA
