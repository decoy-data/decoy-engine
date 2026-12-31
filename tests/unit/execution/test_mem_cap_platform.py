"""The child's memory cap on each platform, and one real capped probe on the host."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _isolated_common
from decoy_engine.execution._probe import probe_peak_bytes
from decoy_engine.release import __version__

_GIB = 1 << 30


class _Resource:
    """A `resource` module whose `setrlimit` refuses, as XNU does for a finite limit."""

    def __init__(self) -> None:
        self.calls = 0

    def setrlimit(self, _kind: int, _limits: tuple[int, int]) -> None:
        self.calls += 1
        raise ValueError("current limit exceeds maximum limit")


@pytest.mark.parametrize("kind", ["data", "as"])
def test_macos_runs_the_child_without_a_cap(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    refusing = _Resource()
    monkeypatch.setattr(_isolated_common, "resource", refusing)
    monkeypatch.setattr(sys, "platform", "darwin")
    _isolated_common.apply_mem_cap(_GIB, kind)
    assert refusing.calls == 0


@pytest.mark.skipif(sys.platform == "win32", reason="no resource module")
def test_a_refused_cap_is_an_error_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_isolated_common, "resource", _Resource())
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ValueError, match="exceeds maximum"):
        _isolated_common.apply_mem_cap(_GIB, "data")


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


@pytest.mark.skipif(sys.platform == "win32", reason="a memory cap needs the resource module")
def test_a_capped_probe_returns_a_measured_peak(tmp_path: Path) -> None:
    """Not faked: a cap that stops the child before it starts gives no number."""
    config, sources = _job(tmp_path, 400_000)
    result = probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=400_000,
        mem_cap_bytes=8 * _GIB,
        engine_version=__version__,
    )
    assert result.estimated_peak_bytes is not None, result.explanation
