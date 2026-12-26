"""T10: `ip_prefix` across the execution routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning, run_mask_pipeline_chunked
from decoy_engine.execution._chunked_fk_vocab import CHUNK_SAFE_STRATEGIES
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.native._requirements import (
    NATIVE_KERNEL_STRATEGIES,
    NATIVE_POOL_STRATEGIES,
)
from decoy_engine.execution.native._route_decline_codes import KERNEL_LESS_FAMILY
from decoy_engine.execution.out_of_core import _compat
from decoy_engine.plan import PlanCompileError
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.ip_prefix import _run as r

VALUES = ["198.51.100.23", None, "2001:db8::1", "bad", "198.51.100.23"] * 3


def _run(tmp_path: Path, **options: Any) -> Any:
    config, source = r.single_table(VALUES, tmp_path)
    options.setdefault("auto_chunk", False)
    options.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    return run_pipeline(config, sources={"t": source}, engine_version="t", **options)


def test_the_strategy_has_a_python_handler_only() -> None:
    assert "ip_prefix" not in OPERATORS
    assert "ip_prefix" not in CHUNK_SAFE_STRATEGIES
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


def test_stream_is_refused_on_a_single_table(tmp_path: Path) -> None:
    config, _ = r.single_table(VALUES, tmp_path)
    target = tmp_path / "out"
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(
            config,
            sources={"t": LazySource(Path(config["sources"]["t"]["path"]))},
            sink=ParquetTransactionalSink(target),
            engine_version="t",
            execution_mode="stream",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    assert caught.value.code == "streaming_unavailable"


@pytest.mark.parametrize(
    "entry", [run_mask_pipeline_chunked, run_mask_chunked], ids=["pandas", "native"]
)
def test_the_direct_chunked_entries_decline(entry: Any, tmp_path: Path) -> None:
    config, source = r.single_table(VALUES, tmp_path)
    schema: dict[str, pa.Schema] = (
        {} if entry is run_mask_chunked else {"source_schema": source.schema}
    )
    with pytest.raises(PlanCompileError) as caught:
        list(
            entry(
                config,
                iter([source]),
                table="t",
                engine_version="t",
                key_provider=THROWAWAY_KEY_PROVIDER,
                **schema,
            )
        )
    assert caught.value.code == "strategy_not_chunk_safe"
