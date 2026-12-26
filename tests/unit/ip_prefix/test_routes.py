"""T10, T14, T14c: `ip_prefix` across the execution routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning, run_mask_pipeline_chunked
from decoy_engine.execution._chunked_fk_vocab import CHUNK_SAFE_STRATEGIES
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._strategies._ip_prefix import IpPrefixStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.native._requirements import (
    NATIVE_KERNEL_STRATEGIES,
    NATIVE_POOL_STRATEGIES,
)
from decoy_engine.execution.native._route_decline_codes import KERNEL_LESS_FAMILY
from decoy_engine.execution.out_of_core import _compat
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.ip_prefix import _run as r

VALUES = ["198.51.100.23", None, "2001:db8::1", "bad", "198.51.100.23"] * 3


def _run(tmp_path: Path, **options: Any) -> Any:
    config, source = r.single_table(VALUES, tmp_path)
    options.setdefault("auto_chunk", False)
    options.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    return run_pipeline(config, sources={"t": source}, engine_version="t", **options)


def test_the_strategy_has_a_python_handler_and_is_chunk_safe() -> None:
    assert "ip_prefix" not in OPERATORS
    assert "ip_prefix" in CHUNK_SAFE_STRATEGIES
    assert "ip_prefix" not in _compat._SUPPORTED_WORK_STRATEGIES
    assert "ip_prefix" not in NATIVE_KERNEL_STRATEGIES | NATIVE_POOL_STRATEGIES
    assert KERNEL_LESS_FAMILY["ip_prefix"].value == "kernel_less_per_row_text"


def test_every_single_table_route_that_runs_writes_the_same_bytes(tmp_path: Path) -> None:
    reference = _run(tmp_path, tuning=RunTuning(unified_slice=False)).outputs["t"]
    unified = _run(tmp_path)
    assert unified.outputs["t"].equals(reference)
    assert "kernel_less_per_row_text" in repr(unified.quality_metrics)
    lane = _run(tmp_path, auto_chunk=True, auto_chunk_threshold_rows=1, chunk_size_rows=2)
    assert lane.outputs["t"].equals(reference)


def test_forced_out_of_core_is_refused_on_a_single_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no_relationships"):
        _run(tmp_path, execution_mode="out_of_core")


# One prefix with 200 addresses, over the limit of the direct way in the whole frame and under
# it in a small chunk; then IPv6, a cell that is no address and a null.
DENSE = [f"10.1.0.{i}" for i in range(200)] + ["2001:db8::1", None, "bad", "10.1.0.0", "bad"]


def _chunks(source: pa.Table, size: int) -> list[pa.Table]:
    return [source.slice(i, size) for i in range(0, source.num_rows, size)]


def _malformed(warnings: Any) -> int:
    return sum(w.detail["malformed_count"] for w in warnings if w.code.startswith("ip_prefix"))


@pytest.mark.parametrize("size", [1, 2, 7, len(DENSE)])
def test_every_chunked_route_writes_the_whole_frame_bytes(size: int, tmp_path: Path) -> None:
    config, source = r.single_table(DENSE, tmp_path)

    def run(**options: Any) -> Any:
        options.setdefault("auto_chunk", False)
        return run_pipeline(
            config,
            sources={"t": source},
            engine_version="t",
            key_provider=THROWAWAY_KEY_PROVIDER,
            **options,
        )

    whole = run(execution_mode="full_frame")
    want = whole.outputs["t"]
    chunked = run(auto_chunk=True, auto_chunk_threshold_rows=1, chunk_size_rows=size)
    assert chunked.outputs["t"].equals(want)
    target = tmp_path / "out"
    streamed = run_pipeline(
        config,
        sources={"t": LazySource(Path(config["sources"]["t"]["path"]))},
        sink=ParquetTransactionalSink(target),
        engine_version="t",
        execution_mode="stream",
        chunk_size_rows=size,
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    assert pq.read_table(target / "t.parquet").equals(want)
    # The lane reports equal per-chunk warnings once, so its total is not the run's count.
    for result in (chunked, streamed):
        assert 1 <= _malformed(result.warnings) <= _malformed(whole.warnings) == 2
    per_chunk: list[Any] = []
    direct = list(
        run_mask_pipeline_chunked(
            config,
            iter(_chunks(source, size)),
            table="t",
            engine_version="t",
            source_schema=source.schema,
            key_provider=THROWAWAY_KEY_PROVIDER,
            chunk_result_sink=per_chunk,
        )
    )
    assert sum(_malformed(result.warnings) for result in per_chunk) == 2
    native = list(
        run_mask_chunked(
            config,
            iter(_chunks(source, size)),
            table="t",
            engine_version="t",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )
    for outputs in (direct, native):
        # Read cell by cell: a chunk of only nulls has the null type on these two entries.
        cells = [v for chunk in outputs for v in chunk.column("ip").to_pylist()]
        assert cells == want.column("ip").to_pylist()


def test_non_text_cell_in_a_later_chunk_fails_and_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _ = r.single_table(VALUES, tmp_path)
    real = IpPrefixStrategyHandler.run
    calls: list[int] = []

    def third_chunk_holds_an_integer(self: Any, df: Any, column: str, *args: Any) -> Any:
        calls.append(len(df))
        if len(calls) == 3:
            df = df.astype(object)
            df.iloc[0, df.columns.get_loc(column)] = 7
        return real(self, df, column, *args)

    monkeypatch.setattr(IpPrefixStrategyHandler, "run", third_chunk_holds_an_integer)
    target = tmp_path / "out"
    with pytest.raises(StrategyError) as caught:
        run_pipeline(
            config,
            sources={"t": LazySource(Path(config["sources"]["t"]["path"]))},
            sink=ParquetTransactionalSink(target),
            engine_version="t",
            execution_mode="stream",
            chunk_size_rows=4,
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    assert caught.value.code == "ip_prefix_requires_text"
    assert len(calls) == 3
    assert not [p for p in target.rglob("*") if p.is_file()]
