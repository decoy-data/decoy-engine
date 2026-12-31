"""A hard memory cap needs Linux: the probe leaves it out on macOS and `run_pipeline_isolated`
refuses it there."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._isolated_common import IsolatedRunResult
from decoy_engine.execution._isolated_run import run_pipeline_isolated
from decoy_engine.execution._probe import probe_peak_bytes
from decoy_engine.execution.isolated import _memory_cap
from decoy_engine.release import __version__

_GIB = 1 << 30
_ROWS = 400_000


def _job(tmp_path: Path, rows: int) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    table = pa.table({"a": [f"v{i}" for i in range(rows)]})
    pq.write_table(table, tmp_path / "t.parquet")
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "tables": [{"name": "t", "columns": [{"name": "a", "strategy": "redact"}]}],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
    }
    return PipelineConfig.model_validate(config).model_dump(), {"t": table}


@pytest.mark.parametrize(("platform", "sent"), [("darwin", None), ("linux", 8 * _GIB)])
def test_the_probe_caps_its_child_only_where_it_can(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str, sent: int | None
) -> None:
    config, sources = _job(tmp_path, _ROWS)
    seen: list[int | None] = []

    def child(_config: Any, _sources: Any, **kwargs: Any) -> IsolatedRunResult:
        seen.append(kwargs["mem_cap_bytes"])
        return IsolatedRunResult(
            outcome="crashed",
            isolated=True,
            peak_rss_mb=None,
            outputs=None,
            quality_metrics={},
            table_kinds={},
            returncode=1,
            signal_number=None,
            error=None,
        )

    monkeypatch.setattr(_memory_cap, "host_is_darwin", lambda: platform == "darwin")
    probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=_ROWS,
        mem_cap_bytes=8 * _GIB,
        run_isolated=child,
        engine_version=__version__,
    )
    assert seen == [sent]


def test_macos_refuses_a_cap_before_a_child_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _job(tmp_path, 10)

    def no_child(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a child was started")

    monkeypatch.setattr(subprocess, "Popen", no_child)
    monkeypatch.setattr(_memory_cap, "host_is_darwin", lambda: True)
    with pytest.raises(ExecutionError) as refused:
        run_pipeline_isolated(config, sources, mem_cap_bytes=8 * _GIB, engine_version=__version__)
    assert refused.value.code == reasons.runtime.ISOLATED_MEMORY_CAP_UNSUPPORTED


@pytest.mark.skipif(sys.platform == "win32", reason="a memory cap needs the resource module")
def test_a_capped_probe_returns_a_measured_peak(tmp_path: Path) -> None:
    """Not faked: a cap that stops the child before it starts gives no number."""
    config, sources = _job(tmp_path, _ROWS)
    result = probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=_ROWS,
        mem_cap_bytes=8 * _GIB,
        engine_version=__version__,
    )
    assert result.estimated_peak_bytes is not None, result.reason
