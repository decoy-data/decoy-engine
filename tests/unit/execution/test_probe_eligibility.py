"""A memory probe starts a child only when the child can measure the run, and a run that was not
measured says why.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _probe, _transforms_admission
from decoy_engine.execution.physical import _snapshot
from decoy_engine.execution.pipeline import _probe_eligibility as eligibility
from decoy_engine.keyprovider import SecretKeyProvider
from decoy_engine.providers_v2 import ProviderRegistry, register_faker_provider_v2
from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2

_ENV = "DECOY_PROBE_TEST_SECRET"
ROWS = 40


def _job(tmp_path: Path, rows: int, *, ref: bool = False, **extra: Any) -> tuple[dict, pa.Table]:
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
        **extra,
    }
    return PipelineConfig.model_validate(raw).model_dump(), table


def _run(config: dict, table: pa.Table, **kwargs: Any) -> Any:
    return run_pipeline(
        config, {"t": table}, engine_version="eligibility", auto_chunk=False, **kwargs
    )


def _probe_job(config: dict, table: pa.Table, **kwargs: Any) -> _probe.ProbeResult:
    """A probe whose two sizes differ, so it is not too small to need a measurement."""
    return _probe.probe_peak_bytes(
        config,
        {"t": table},
        reference_table="t",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.25, 0.5),
        engine_version="eligibility",
        **kwargs,
    )


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    started: list[list[str]] = []
    real = subprocess.Popen

    def popen(cmd: list[str], *args: Any, **kwargs: Any) -> Any:
        if "decoy_engine.execution._isolated_worker" in cmd:
            started.append(cmd)
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    return started


def _causes(result: Any) -> list[str]:
    return [w.detail["cause"] for w in result.warnings if w.code == "memory_not_measured"]


def test_a_run_keyed_by_a_provider_object_starts_no_child_and_says_why(
    tmp_path: Path, children: list, caplog: pytest.LogCaptureFixture
) -> None:
    provider = SecretKeyProvider(b"p" * 32, key_version="v1")
    with caplog.at_level(logging.INFO, logger=eligibility.__name__):
        result = _run(*_job(tmp_path, 40_000), key_provider=provider)
    assert children == []
    assert _causes(result) == ["key_provider_object"]
    assert "global_settings.mask_secret_ref" in result.warnings[-1].detail["message"]
    assert "memory was not measured: key_provider_object" in caplog.text


@pytest.mark.serial
@pytest.mark.skipif(sys.platform != "linux", reason="peak memory is measured on Linux")
def test_a_run_keyed_by_a_ref_is_measured_and_carries_no_notice(
    tmp_path: Path, children: list, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    result = _run(*_job(tmp_path, 40_000, ref=True))
    assert len(children) == 2
    assert _causes(result) == []


@pytest.mark.parametrize("ref", [True, False], ids=["env-ref", "provider-object"])
def test_a_small_job_needs_no_measurement_and_says_so_in_the_log_only(
    tmp_path: Path,
    children: list,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    ref: bool,
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    with caplog.at_level(logging.INFO, logger=eligibility.__name__):
        result = _run(*_job(tmp_path, 40, ref=ref))
    assert children == []
    assert _causes(result) == []
    assert "memory measurement not needed" in caplog.text
    assert "memory was not measured" not in caplog.text


def test_the_direct_probe_asks_the_same_question(tmp_path: Path, children: list) -> None:
    assert _probe_job(*_job(tmp_path, ROWS)).cause == "key_provider_object"
    assert children == []


@pytest.mark.parametrize(
    ("held", "cause"),
    [
        ({"registry": ProviderRegistry({})}, "custom_registry"),
        ({"derive_key": lambda *a: b""}, "input_not_passed"),
        ({"base_dir": "/tmp"}, "input_not_passed"),
        ({"instance_default_locale": "de_DE"}, "input_not_passed"),
    ],
)
def test_what_the_run_holds_beside_its_config_stops_the_child(
    tmp_path: Path, children: list, monkeypatch: pytest.MonkeyPatch, held: dict, cause: str
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    with eligibility.holding(**held):
        assert _probe_job(*_job(tmp_path, ROWS, ref=True)).cause == cause
    assert children == []


def test_a_quarantine_file_of_the_caller_is_not_given_to_a_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, children: list
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    config, table = _job(tmp_path, ROWS, ref=True)
    config["quarantine"] = {"enabled": True, "output_path": str(tmp_path / "users.jsonl")}
    assert _probe_job(config, table).cause == "input_not_passed"
    assert children == []


def test_a_registered_faker_callback_stops_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    config, _ = _job(tmp_path, ROWS, ref=True)
    config["tables"][0]["columns"][1] = {
        "name": "note",
        "strategy": "faker",
        "provider": "address_city",
    }
    assert eligibility.probe_obstacle(config, {}) is None
    register_faker_provider_v2("address_city", lambda fake: "x" * 500)
    try:
        assert eligibility.probe_obstacle(config, {}) == "faker_callback"
    finally:
        _unregister_faker_provider_v2("address_city")


def test_the_snapshot_holds_its_registry_for_the_same_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "ab" * 32)
    config, table = _job(tmp_path, ROWS, ref=True)
    seen: list[str | None] = []

    class _StopError(Exception):
        pass

    def signals(cfg: dict, **kwargs: Any) -> Any:
        seen.append(eligibility.probe_obstacle(cfg, {}))
        raise _StopError

    monkeypatch.setattr(_transforms_admission, "admission_signals", signals)
    with pytest.raises(_StopError):
        _snapshot.capture_physical_plan_inputs(
            config, {"t": table}, engine_version="x", base_dir=tmp_path
        )
    assert seen == ["input_not_passed"]
