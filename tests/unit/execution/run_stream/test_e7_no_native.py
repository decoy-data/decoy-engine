"""RUN-STREAM E7 (AT-E7a, AT-E7b, C4): `unified_slice_enabled=False` reaches the chunked lane.

Plan: docs/plans/2026-11-25-run-stream.md, section 17.9 and 17.14 (C4). The flag used to be read
only by the unified slice, so a chunked run kept compiled kernels with the flag off. The lane now
sends every table to the oracle with the coded decline `native_off_requested`, and picks no
passthrough carry (the oracle converts every column, as base `--chunked` does).

The compiled-kernel cells need the companion and skip without it. The carry cells and the unit
cells do not, so they hold on every box.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import ExecutionError, RunTuning, reasons
from decoy_engine.execution import _pipeline_context
from decoy_engine.execution._chunked_carry import is_stock_adapter
from decoy_engine.execution._pandas_adapter import NativeOffPandasAdapter, PandasExecutionAdapter
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from decoy_engine.execution.pipeline import route_summary
from decoy_engine.profile._readers import LazySource
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.run_stream import _support as rs

CODE = "native_off_requested"


def _hashed_job(tmp_path: Path) -> tuple[dict[str, Any], Any, pa.Table]:
    table = rs.two_column_table(200)
    cfg, source = rs.single_table_job(
        tmp_path, table, [support.hash_col("r"), support.pass_col("p")]
    )
    return cfg, source, table


def _resident_cfg(tmp_path: Path, table: pa.Table, columns: list[dict[str, Any]]) -> dict[str, Any]:
    return support.make_cfg(columns, path=support.write_source(table, tmp_path / "s.parquet"))


def _oracle(cfg: dict[str, Any], table: pa.Table) -> pa.Table:
    """The flag-off resident full-frame result: the oracle the lane must match."""
    result = support.run_full_frame(cfg, table, tuning=RunTuning(unified_slice=False))
    return result.outputs[support.TABLE]


def _output(path: Path) -> pa.Table:
    return pq.read_table(path / "t.parquet")


@support.NEEDS_COMPANION
def test_stream_with_the_flag_on_runs_a_compiled_kernel(tmp_path: Path) -> None:
    # The control: without it, "no compiled kernel" below could be a box that never had one.
    cfg, source, _ = _hashed_job(tmp_path)
    sink, _target = rs.real_sink(tmp_path)
    result: Any = rs.run_stream(cfg, {support.TABLE: source}, sink)
    assert route_summary(result.quality_metrics).compiled_kernel_ran is True


@support.NEEDS_COMPANION
def test_at_e7a_strict_stream_with_the_flag_off_runs_the_oracle(tmp_path: Path) -> None:
    cfg, source, table = _hashed_job(tmp_path)
    sink, target = rs.real_sink(tmp_path)
    result: Any = rs.run_stream(
        cfg, {support.TABLE: source}, sink, tuning=RunTuning(unified_slice=False)
    )

    summary = route_summary(result.quality_metrics)
    assert summary.route == "auto_chunk"
    assert summary.compiled_kernel_ran is False
    assert summary.native_executed is False
    assert summary.native == f"declined: {CODE}"
    assert result.quality_metrics["chunked_route"]["reroute_reason"] == CODE
    got = _output(target)
    expected = _oracle(cfg, table)
    assert got.schema.equals(expected.schema)
    assert got.equals(expected)


@support.NEEDS_COMPANION
def test_at_e7b_plain_auto_chunk_with_the_flag_off_runs_the_oracle(tmp_path: Path) -> None:
    table = rs.two_column_table(support.ROWS)
    cfg = _resident_cfg(tmp_path, table, [support.hash_col("r"), support.pass_col("p")])

    on: Any = support.run_default(cfg, table)
    assert route_summary(on.quality_metrics).compiled_kernel_ran is True

    off: Any = support.run_default(cfg, table, tuning=RunTuning(unified_slice=False))
    summary = route_summary(off.quality_metrics)
    assert summary.route == "auto_chunk"
    assert summary.compiled_kernel_ran is False
    assert summary.native == f"declined: {CODE}"
    expected = _oracle(cfg, table)
    assert off.outputs[support.TABLE].schema.equals(expected.schema)
    assert off.outputs[support.TABLE].equals(expected)


def test_the_decline_is_a_registered_value_free_route_reason() -> None:
    assert RouteDeclineCode.NATIVE_OFF_REQUESTED.value == CODE
    spec = reasons.route.NATIVE_OFF_REQUESTED.spec
    # A release stamps `since` with its version, so pin only that the field is set.
    assert spec.since
    assert "{" not in spec.summary


@pytest.mark.parametrize(("flag", "expected"), [(False, NativeOffPandasAdapter), (True, None)])
def test_the_run_context_holds_the_adapter_the_flag_selects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: bool, expected: type | None
) -> None:
    seen: list[Any] = []
    real = _pipeline_context.decide_route

    def spy(ctx: Any) -> Any:
        seen.append(type(ctx.adapter))
        return real(ctx)

    monkeypatch.setattr(_pipeline_context, "decide_route", spy)
    table = rs.two_column_table(4)
    cfg = _resident_cfg(tmp_path, table, [support.redact_col("r"), support.pass_col("p")])
    support.run_full_frame(cfg, table, tuning=RunTuning(unified_slice=flag))
    assert seen == [expected or PandasExecutionAdapter]


def test_the_native_off_adapter_selects_no_passthrough_carry() -> None:
    assert is_stock_adapter(PandasExecutionAdapter()) is True
    assert is_stock_adapter(NativeOffPandasAdapter()) is False


def _t64_table(rows: int, *, bad: str = "last") -> pa.Table:
    """One value is unrepresentable (a nanosecond part), in the first or the last chunk."""
    values = [1_000 * i for i in range(rows)]
    values[0 if bad == "first" else -1] = 3_600_000_000_000 + 987654321
    return pa.table(
        {
            "t": pa.array(values, pa.time64("ns")),
            "r": pa.array([f"r{i}" for i in range(rows)], pa.string()),
        }
    )


# An early value fails in the profile; a late chunk fails in the pandas conversion.
_REFUSALS = {"source_column_unrepresentable", "full_frame_value_unrepresentable"}
_MARKERS = ("987654321", "out of range", "nanoseconds", "-1000000")


def _t64_job(tmp_path: Path, table: pa.Table) -> tuple[dict[str, Any], Any]:
    path = support.write_source(table, tmp_path / "t.parquet")
    cfg = support.make_cfg([support.redact_col("r"), support.pass_col("t")], path=path)
    return cfg, LazySource(Path(path))


def test_c4_the_default_stream_carries_an_unread_time64_value(tmp_path: Path) -> None:
    # The stock adapter lets the column bypass the oracle's conversion: the value publishes.
    table = _t64_table(4)
    cfg, source = _t64_job(tmp_path, table)
    sink, target = rs.real_sink(tmp_path)
    rs.run_stream(cfg, {support.TABLE: source}, sink, chunk_size_rows=2)
    assert _output(target).column("t").equals(table.column("t"))


@pytest.mark.parametrize("bad", ["first", "last"])
def test_c4_stream_with_the_flag_off_refuses_value_free(tmp_path: Path, bad: str) -> None:
    cfg, source = _t64_job(tmp_path, _t64_table(4, bad=bad))
    sink, target = rs.real_sink(tmp_path)
    with pytest.raises(ExecutionError) as caught:
        rs.run_stream(
            cfg,
            {support.TABLE: source},
            sink,
            chunk_size_rows=2,
            tuning=RunTuning(unified_slice=False),
        )
    assert caught.value.code in _REFUSALS
    for marker in _MARKERS:
        assert marker not in str(caught.value)
    assert not (target / "t.parquet").exists()


@pytest.mark.parametrize("bad", ["first", "last"])
def test_c4_plain_auto_chunk_with_the_flag_off_refuses(tmp_path: Path, bad: str) -> None:
    # Three chunks of `support.CHUNK`, so the lane (not full frame) runs.
    table = _t64_table(support.CHUNK * 2 + 4, bad=bad)
    cfg = _resident_cfg(tmp_path, table, [support.redact_col("r"), support.pass_col("t")])
    default = support.run_default(cfg, table)  # the default lane carries the column and runs
    assert default.outputs[support.TABLE].column("t").equals(table.column("t"))
    with pytest.raises(ExecutionError) as caught:
        support.run_default(cfg, table, tuning=RunTuning(unified_slice=False))
    assert caught.value.code in _REFUSALS
    for marker in _MARKERS:
        assert marker not in str(caught.value)


@pytest.mark.parametrize("bad", ["false", 0, None])
def test_a_non_bool_flag_is_refused_coded_before_an_adapter_is_chosen(
    tmp_path: Path, bad: Any
) -> None:
    from decoy_engine.execution._substrate import select_execution_adapter

    with pytest.raises(ExecutionError) as direct:
        select_execution_adapter(native_enabled=bad)
    assert direct.value.code == "invalid_execution_knob"
    table = rs.two_column_table(4)
    cfg = _resident_cfg(tmp_path, table, [support.redact_col("r"), support.pass_col("p")])
    with pytest.raises(ExecutionError) as run:
        support.run_full_frame(cfg, table, tuning=RunTuning(unified_slice=bad))
    assert run.value.code == "invalid_execution_knob"
    # The knob name rode in the old prose; the text is now the catalog summary alone.
    assert str(run.value) == reasons.get("runtime", run.value.code).summary
