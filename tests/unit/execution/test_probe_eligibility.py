"""A job keyed by a provider object starts no probe child, and a large run that was not measured
says so once.
"""

from __future__ import annotations

import dataclasses
import functools
import logging
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _probe
from decoy_engine.execution._isolated_common import IsolatedRunResult
from decoy_engine.execution._isolated_run import run_pipeline_isolated
from decoy_engine.execution.pipeline import _native_notice
from decoy_engine.keyprovider import SecretKeyProvider

_ENV = "DECOY_PROBE_TEST_SECRET"
_PROVIDER = SecretKeyProvider(b"p" * 32, key_version="v1")


def _job(tmp_path: Path, rows: int, *, ref: bool = False) -> tuple[dict, pa.Table]:
    """A keyed job with a near-unique column, so the full-frame route asks for a measurement."""
    table = pa.table({"email": [f"u{i}@example.test" for i in range(rows)], "note": ["n"] * rows})
    source = tmp_path / "in.parquet"
    pq.write_table(table, source)
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, **({"mask_secret_ref": f"env:{_ENV}"} if ref else {})},
        "sources": {"t": {"type": "file", "path": str(source), "format": "parquet"}},
        "targets": {
            "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "email", "strategy": "hash", "namespace": "ns"},
                    {"name": "note", "strategy": "redact"},
                ],
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), table


def _run(config: dict, table: pa.Table, **kwargs: Any) -> Any:
    return run_pipeline(
        config, {"t": table}, engine_version="eligibility", auto_chunk=False, **kwargs
    )


def _notices(result: Any) -> list[dict[str, Any]]:
    return [dict(w.detail) for w in result.warnings if w.code == "memory_not_measured"]


def _probe_job(config: dict, table: pa.Table, **kwargs: Any) -> _probe.ProbeResult:
    return _probe.probe_peak_bytes(
        config,
        {"t": table},
        reference_table="t",
        target_rows=30_000,
        floor_rows=1,
        probe_fractions=(0.25, 0.5),
        engine_version="eligibility",
        **kwargs,
    )


def _runner(*results: IsolatedRunResult) -> Any:
    queue = list(results)
    return lambda *a, **k: queue.pop(0)


def _child(outcome: str, peak: float | None = None, error: str | None = None) -> IsolatedRunResult:
    return IsolatedRunResult(
        outcome=outcome,
        peak_rss_mb=peak,
        outputs=None,
        quality_metrics={},
        table_kinds={},
        returncode=0,
        signal_number=None,
        error=error,
        isolated=True,
    )


@pytest.mark.parametrize("ref", [False, True], ids=["provider-only", "provider-beside-a-ref"])
def test_a_job_keyed_by_a_provider_object_starts_no_child_and_says_why_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ref: bool
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    started: list[str] = []
    monkeypatch.setattr(
        "subprocess.Popen", lambda *a, **k: started.append("child") or pytest.fail("child")
    )
    result = _run(*_job(tmp_path, 40_000, ref=ref), key_provider=_PROVIDER)
    assert started == []
    [detail] = _notices(result)
    assert detail["cause"] == "key_provider_object"
    assert "global_settings.mask_secret_ref" in detail["message"]


@pytest.mark.parametrize(("rows", "noticed"), [(19_999, 0), (20_000, 1)])
def test_the_notice_starts_at_twenty_thousand_rows(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, rows: int, noticed: int
) -> None:
    with caplog.at_level(logging.INFO, logger=_native_notice.__name__):
        result = _run(*_job(tmp_path, rows), key_provider=_PROVIDER)
    assert len(_notices(result)) == noticed
    assert "memory was not measured" in caplog.text


@pytest.mark.serial
@pytest.mark.skipif(sys.platform != "linux", reason="peak memory is measured on Linux")
def test_a_job_keyed_by_a_ref_is_measured_and_carries_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    assert _notices(_run(*_job(tmp_path, 40_000, ref=True))) == []


@pytest.mark.parametrize("wrapped", [False, True], ids=["runner", "wrapped-runner"])
def test_the_direct_probe_starts_no_child_for_a_provider_object(
    tmp_path: Path, wrapped: bool
) -> None:
    def never(*args: Any, **kwargs: Any) -> IsolatedRunResult:
        raise AssertionError("a runner was called")

    runner = functools.partial(never) if wrapped else run_pipeline_isolated
    result = _probe_job(*_job(tmp_path, 40), key_provider=_PROVIDER, run_isolated=runner)
    assert result.failure == "key_provider_object"


def test_a_failed_child_is_named_by_its_class_only_and_a_later_success_clears_it(
    tmp_path: Path,
) -> None:
    config, table = _job(tmp_path, 40)
    failed = _child("crashed", error="ValueError [some_code] CELL-MARKER")
    measured = (_child("completed", 100.0), _child("completed", 120.0))
    with _native_notice.memory_scope(None):
        _probe_job(config, table, run_isolated=_runner(failed))
        [detail] = _notices(_native_notice.with_memory_notice(_Result()))
        assert detail["cause"] == "child_failed" and detail["error_class"] == "ValueError"
        assert "CELL-MARKER" not in str(detail)
        _probe_job(config, table, run_isolated=_runner(*measured))
        assert _notices(_native_notice.with_memory_notice(_Result())) == []


@dataclasses.dataclass
class _Result:
    warnings: tuple = ()
