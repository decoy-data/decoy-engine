"""A memory probe writes no file the config names: every output path of its config points into a
folder of the probe's own, which is gone when the run of the sample is over.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import signal
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import BaseModel

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import ExecutionError, _probe
from decoy_engine.execution._probe_scale import downscale_config
from tests.integration.row_errors._jobs import BIG, int_job

_ENV = "DECOY_PROBE_PATHS_SECRET"


def test_a_probe_writes_no_file_the_config_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources, users_file = int_job(tmp_path, values=[101, BIG, 101, 101, 101, 101])
    config["global_settings"]["mask_secret_ref"] = f"env:{_ENV}"
    monkeypatch.setenv(_ENV, "ab" * 32)
    seen: list[Any] = []
    real = _probe.run_pipeline_isolated

    def runner(cfg: dict, *args: Any, **kwargs: Any) -> Any:
        target = Path(cfg["quarantine"]["output_path"])
        result = real(cfg, *args, **kwargs)
        seen.append((target, target.exists(), result.outcome))
        return result

    _probe.probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.5, 1.0),
        engine_version="x",
        run_isolated=runner,
    )
    assert [outcome for _, _, outcome in seen] == ["completed", "completed"]
    # The sample does write its quarantine rows: the write is part of the memory measured.
    assert [written for _, written, _ in seen] == [True, True]
    assert not users_file.exists()
    for target, _, _ in seen:
        assert target != users_file
        assert not target.parent.exists()
    assert config["quarantine"]["output_path"] == str(users_file)


def test_a_quarantine_file_of_an_earlier_run_stays_byte_identical(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources, users_file = int_job(tmp_path, values=[101, BIG] * 3)
    config["global_settings"]["mask_secret_ref"] = f"env:{_ENV}"
    monkeypatch.setenv(_ENV, "ab" * 32)
    earlier = b'{"row": "of an earlier run"}\n'
    users_file.write_bytes(earlier)
    ran = _probe.probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.5, 1.0),
        engine_version="x",
    )
    assert ran.low_point is not None and ran.high_point is not None, ran.reason
    assert users_file.read_bytes() == earlier


def test_a_refused_run_leaves_the_quarantine_file_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _, users_file = int_job(tmp_path, values=[101, BIG, 101])
    config["global_settings"]["mask_secret_ref"] = f"env:{_ENV}"
    monkeypatch.setenv(_ENV, "ab" * 32)
    earlier = b'{"row": "of an earlier run"}\n'
    users_file.write_bytes(earlier)
    # The near-unique column leaves the answer to the sample runs. Enough rows that the two
    # samples differ in size.
    rows = 40_000
    table = pa.table(
        {
            "code": pa.array([101, BIG] + [101] * (rows - 2), pa.int64()),
            "id": pa.array([f"u{i}" for i in range(rows)]),
        }
    )
    pq.write_table(table, config["sources"]["t"]["path"])
    config["tables"][0]["columns"].append({"name": "id", "strategy": "passthrough"})
    run_child = _probe.run_pipeline_isolated
    child_outcomes: list[str] = []

    def measured_over_budget(cfg: dict, sources: dict, **kwargs: Any) -> Any:
        """A real sample run, reporting a peak the test sets: 1 MiB for each of its rows."""
        result = run_child(cfg, sources, **{**kwargs, "mem_cap_bytes": None})
        child_outcomes.append(result.outcome)
        return dataclasses.replace(result, peak_rss_mb=float(sources["t"].num_rows))

    monkeypatch.setitem(
        _probe.probe_peak_bytes.__kwdefaults__, "run_isolated", measured_over_budget
    )
    monkeypatch.setattr(
        "decoy_engine.execution.out_of_core.detect_effective_memory_bytes", lambda: 1 << 30
    )
    sample_wrote: list[bool] = []
    real = _probe.private_outputs

    @contextlib.contextmanager
    def watched(cfg: dict) -> Iterator[dict]:
        with real(cfg) as child:
            yield child
            sample_wrote.append(Path(child["quarantine"]["output_path"]).exists())

    monkeypatch.setattr(_probe, "private_outputs", watched)
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(config, {"t": table}, engine_version="x", auto_chunk=False)
    assert refused.value.code == "nonfk_full_frame_capacity_exceeded"
    assert child_outcomes == ["completed", "completed"]
    assert sample_wrote == [True, True], "the refusal must follow sample runs that wrote"
    assert users_file.read_bytes() == earlier


@pytest.mark.parametrize("ending", ["failed", "killed"])
def test_the_output_folder_is_gone_however_the_sample_run_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    config, sources, _ = int_job(tmp_path, values=[101, BIG] * 3)
    config["global_settings"]["mask_secret_ref"] = f"env:{_ENV}"
    monkeypatch.setenv(_ENV, "ab" * 32)
    folders: list[Path] = []
    outcomes: list[tuple[str, bool]] = []
    spawned: list[int] = []
    real = _probe.run_pipeline_isolated

    def on_spawn(pid: int) -> None:
        spawned.append(pid)
        if ending == "killed":
            os.kill(pid, signal.SIGKILL)

    def runner(cfg: dict, *args: Any, **kwargs: Any) -> Any:
        folders.append(Path(cfg["quarantine"]["output_path"]).parent)
        assert folders[-1].is_dir()
        if ending == "failed":
            # The bad cell now ends the run, which only the child reading the rows can find.
            cfg["quarantine"]["triggers"] = ["validation_fail"]
        result = real(cfg, *args, on_spawn=on_spawn, **kwargs)
        outcomes.append((result.outcome, result.isolated))
        return result

    result = _probe.probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.5, 1.0),
        engine_version="x",
        run_isolated=runner,
    )
    assert not result.conclusive and result.low_point is None
    assert len(spawned) == 1 and outcomes[0][1] and outcomes[0][0] != "completed", outcomes
    assert folders and not any(folder.exists() for folder in folders)


def test_the_paths_a_caller_passes_are_not_given_to_the_sample_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources, _ = int_job(tmp_path, values=[101, BIG] * 3)
    config["global_settings"]["mask_secret_ref"] = f"env:{_ENV}"
    monkeypatch.setenv(_ENV, "ab" * 32)
    quarantine, output, staging = (tmp_path / name for name in ("mine.jsonl", "out", "staging"))
    ran = _probe.probe_peak_bytes(
        config,
        sources,
        reference_table="t",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.5, 1.0),
        engine_version="x",
        quarantine_path=str(quarantine),
        output_dir=str(output),
        staging_dir=str(staging),
    )
    assert ran.low_point is not None and ran.high_point is not None, ran.reason
    assert not quarantine.exists() and not output.exists() and not staging.exists()


@pytest.mark.parametrize("answer", ["unknown reference table", "key provider object"])
def test_an_answer_given_without_a_sample_run_makes_no_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    config, sources, _ = int_job(tmp_path, values=[101, 101])

    def no_folder(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no sample run starts, so no folder is wanted")

    monkeypatch.setattr("decoy_engine.fileaccess.allocate_protected_dir", no_folder)
    provider = {"key_provider": object()} if answer == "key provider object" else {}
    ran = _probe.probe_peak_bytes(
        config,
        sources,
        reference_table="t" if provider else "nope",
        target_rows=1_000,
        floor_rows=1,
        probe_fractions=(0.5, 1.0),
        engine_version="x",
        run_isolated=no_folder,
        **provider,
    )
    assert not ran.conclusive
    assert ("key_provider_object" if provider else "no scaled row count") in ran.reason


def _marked_paths(model: type[BaseModel], seen: set[type] | None = None) -> set[str]:
    """`Model.field` for every field of the config schema that carries the path mark."""
    seen = set() if seen is None else seen
    found: set[str] = set()
    if model in seen:
        return found
    seen.add(model)
    for name, info in model.model_fields.items():
        extra = info.json_schema_extra
        if isinstance(extra, dict) and extra.get("x-decoy-path"):
            found.add(f"{model.__name__}.{name}")
        for kind in _models_of(info.annotation):
            found |= _marked_paths(kind, seen)
    return found


def _models_of(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in getattr(annotation, "__args__", ()) for m in _models_of(arg)]


# Marked paths, all of them read by a run.
_MARKED_READS = {
    "FileSource.path",
    "FileSource.column_names_file",
    "S3Source.key",
    "GCSSource.object",
}
# The text fields of the blocks a run writes to, none with a path mark. A probe points these two
# into its own folder.
_REWRITTEN = {"QuarantineConfig.output_path", "FileTarget.path"}
# Names in a store: the sample run stages its output locally, so these stay as they are.
_STORE_NAMES = {
    f"{model}.{name}"
    for model, names in (
        ("S3Target", ("bucket", "key", "region", "endpoint_url", "credentials_ref")),
        ("GCSTarget", ("bucket", "object", "credentials_ref")),
    )
    for name in names
}


def test_every_path_of_the_config_schema_is_known_to_the_probe(tmp_path: Path) -> None:
    assert _marked_paths(PipelineConfig) == _MARKED_READS, (
        "classify a new marked path, here and in the probe"
    )
    written = {
        f"{model.__name__}.{name}"
        for block in ("targets", "quarantine")
        for model in _models_of(PipelineConfig.model_fields[block].annotation)
        for name, info in model.model_fields.items()
        if info.annotation in (str, str | None)
    }
    assert written == _REWRITTEN | _STORE_NAMES, (
        "classify a new field of a written block; a probe points a local path into its own folder"
    )
    config = {
        "quarantine": {"enabled": True, "output_path": "/users/q.jsonl"},
        "targets": {"t": {"type": "file", "path": "/users/out.parquet", "format": "parquet"}},
        "sources": {"t": {"type": "file", "path": "/users/in.parquet", "format": "parquet"}},
    }
    from decoy_engine.execution._probe_scale import private_outputs

    with private_outputs(downscale_config(config, 0.5)) as child:
        assert Path(child["quarantine"]["output_path"]).parent.is_dir()
        assert Path(child["quarantine"]["output_path"]) != Path("/users/q.jsonl")
        assert Path(child["targets"]["t"]["path"]).parent != Path("/users")
        assert child["sources"] == config["sources"]
    assert config["targets"]["t"]["path"] == "/users/out.parquet"
