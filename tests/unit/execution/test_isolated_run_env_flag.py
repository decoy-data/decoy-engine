"""The isolated worker's environment: the marker flag parser and the spawn-time env."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.errors import EnvFlagError
from decoy_engine.execution import run_pipeline, run_pipeline_isolated
from decoy_engine.execution._isolated_common import CAPPED_ENV
from decoy_engine.execution.isolated._environment import PASSED_ON, child_environment
from tests.unit.execution.test_isolated_run import (
    _ENGINE_VERSION,
    _mask_config,
    _mask_sources,
)

_ENV = "DECOY_INSIDE_ISOLATED_WORKER"
BLAS_KNOBS = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")


def _no_spawn(*args: object, **kwargs: object) -> None:
    raise AssertionError("a spawn happened from inside an isolated worker")


@pytest.mark.parametrize("raw", ["1", "yes", "TRUE", "on"])
def test_every_accepted_true_spelling_counts_as_inside_a_worker(
    tmp_path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv(_ENV, raw)
    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", _no_spawn)
    cfg = _mask_config(tmp_path, n_cols=1)
    sources = _mask_sources(tmp_path, n_rows=10, n_cols=1)
    result = run_pipeline_isolated(cfg, sources, engine_version=_ENGINE_VERSION, isolate=True)
    assert result.isolated is False
    assert result.outcome == "completed"


def test_an_unknown_marker_spelling_is_refused_before_any_spawn(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_ENV, "maybe")
    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", _no_spawn)
    cfg = _mask_config(tmp_path, n_cols=1)
    sources = _mask_sources(tmp_path, n_rows=10, n_cols=1)
    with pytest.raises(EnvFlagError) as caught:
        run_pipeline_isolated(cfg, sources, engine_version=_ENGINE_VERSION, isolate=True)
    assert caught.value.variable == _ENV


def test_isolate_false_never_reads_the_marker(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "maybe")
    cfg = _mask_config(tmp_path, n_cols=1)
    sources = _mask_sources(tmp_path, n_rows=10, n_cols=1)
    result = run_pipeline_isolated(cfg, sources, engine_version=_ENGINE_VERSION, isolate=False)
    assert result.outcome == "completed"


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="reads /proc thread counts")
def test_the_spawned_child_starts_no_blas_thread_pool(tmp_path, monkeypatch: pytest.MonkeyPatch):
    # numpy's OpenBLAS starts one thread per host core at import, about 40 MiB of VmData each,
    # charged to the child's RLIMIT_DATA cap before the cap is set (SIGSEGV on a 26-core host).
    # The parent's own setting must not leak through: the capped child decides its pool size.
    for knob in BLAS_KNOBS:
        monkeypatch.setenv(knob, "8")
    seen: dict[str, str] = {}
    real_popen = subprocess.Popen

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs["env"])
        return real_popen(*args, **kwargs)

    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", spy)
    cfg = _mask_config(tmp_path, n_cols=1)
    sources = _mask_sources(tmp_path, n_rows=10, n_cols=1)
    result = run_pipeline_isolated(cfg, sources, engine_version=_ENGINE_VERSION)
    assert result.outcome == "completed"
    assert {k: seen[k] for k in BLAS_KNOBS} == dict.fromkeys(BLAS_KNOBS, "1")
    probe = "import numpy, pathlib; print(pathlib.Path('/proc/self/status').read_text())"
    status = subprocess.run(  # noqa: S603
        [sys.executable, "-c", probe], env=seen, capture_output=True, text=True, check=True
    ).stdout
    threads = next(
        int(line.split()[1]) for line in status.splitlines() if line.startswith("Threads:")
    )
    assert threads == 1


MARKER = "SERVICE_TOKEN_OF_THE_PARENT"
CREDENTIALS = (
    MARKER,
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "VAULT_TOKEN",
    "PGPASSWORD",
    "DECOY_PACK_SIGNING_KEY",
    "DECOY_SFTP_KNOWN_HOSTS",
    "DECOY_CUSTOM_PROVIDERS_DIR",
)


def _seen_by_the_child(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    seen: dict[str, str] = {}
    real_popen = subprocess.Popen

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.update(kwargs["env"])
        return real_popen(*args, **kwargs)

    monkeypatch.setattr("decoy_engine.execution._isolated_run.subprocess.Popen", spy)
    return seen


def test_the_child_gets_no_variable_that_the_job_does_not_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "of-the-parent")
    monkeypatch.setenv("LC_ALL", "C.UTF-8")
    monkeypatch.setenv("TZ", "America/Chicago")
    seen = _seen_by_the_child(monkeypatch)
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    result = run_pipeline_isolated(config, sources, engine_version=_ENGINE_VERSION)
    assert result.outcome == "completed"
    assert not set(CREDENTIALS) & set(seen)
    assert (seen["LC_ALL"], seen["TZ"]) == ("C.UTF-8", "America/Chicago")
    named = set(CAPPED_ENV) | {_ENV}
    allowed = tuple(name.rstrip("*") for name in PASSED_ON)
    assert [name for name in seen if name not in named and not name.startswith(allowed)] == []


def test_the_child_gets_the_variable_of_the_mask_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MY_MASK_SECRET", "ab" * 32)
    monkeypatch.setenv(MARKER, "of-the-parent")
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    config["global_settings"]["mask_secret_ref"] = "env:MY_MASK_SECRET?encoding=hex"
    config["tables"][0]["columns"][0] |= {"strategy": "hash", "namespace": "n"}
    seen = _seen_by_the_child(monkeypatch)
    isolated = run_pipeline_isolated(config, sources, engine_version=_ENGINE_VERSION)
    here = run_pipeline(config, sources, engine_version=_ENGINE_VERSION)
    assert isolated.outputs is not None
    assert isolated.outputs["customers"]["col0"] == here.outputs["customers"]["col0"]
    assert "MY_MASK_SECRET" in seen and MARKER not in seen


@pytest.mark.parametrize("kind", ["s3", "gcs"])
def test_a_job_with_cloud_places_needs_no_cloud_credential_in_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """The caller reads the source and hands the table over; the child opens neither place."""
    for name in CREDENTIALS:
        monkeypatch.setenv(name, "of-the-parent")
    config, sources = _mask_config(tmp_path, n_cols=1), _mask_sources(tmp_path, 10, 1)
    place = {"type": kind, "bucket": "no-such-bucket", "format": "parquet"}
    place["credentials_ref"] = "env:AWS_SECRET_ACCESS_KEY"
    raw = {
        **config,
        "sources": {"customers": {**place, "key": "in.parquet"}},
        "targets": {"customers": {**place, "key": "out.parquet"}},
    }
    seen = _seen_by_the_child(monkeypatch)
    result = run_pipeline_isolated(
        PipelineConfig.model_validate(raw).model_dump(), sources, engine_version=_ENGINE_VERSION
    )
    assert (result.outcome, result.error) == ("completed", None)
    assert not set(CREDENTIALS) & set(seen)


@pytest.mark.parametrize(
    ("settings", "passed"),
    [
        ({}, False),
        ({"post_scan": {"integrity": True}}, False),
        ({"post_scan": {"integrity": True, "detectors": ["regex", "ner"]}}, False),
        ({"post_scan": {"integrity": True, "detectors": ["regex", "classifier"]}}, True),
        ({"global_settings": {"mask_secret_ref": "env:"}}, False),
        ({"global_settings": {"mask_secret_ref": "file:/DECOY_PACK_SIGNING_KEY"}}, False),
    ],
)
def test_the_key_of_a_model_pack_goes_along_when_the_job_loads_one(
    monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], passed: bool
) -> None:
    monkeypatch.setenv("DECOY_PACK_SIGNING_KEY", "ab" * 32)
    assert ("DECOY_PACK_SIGNING_KEY" in child_environment(settings)) is passed
    monkeypatch.delenv("DECOY_PACK_SIGNING_KEY")
    assert "DECOY_PACK_SIGNING_KEY" not in child_environment(settings)
