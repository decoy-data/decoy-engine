"""A memory probe writes no file the config names: every output path of its config points into a
folder of the probe's own, which is gone when the run of the sample is over.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import _probe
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


def _path_fields(model: type[BaseModel], seen: set[type] | None = None) -> set[str]:
    """`Model.field` for every field of the config schema whose name says it holds a path."""
    seen = set() if seen is None else seen
    found: set[str] = set()
    if model in seen:
        return found
    seen.add(model)
    for name, info in model.model_fields.items():
        if any(word in name.split("_") for word in ("path", "file", "dir")):
            found.add(f"{model.__name__}.{name}")
        stack = [info.annotation]
        while stack:
            kind = stack.pop()
            if isinstance(kind, type) and issubclass(kind, BaseModel):
                found |= _path_fields(kind, seen)
            stack.extend(getattr(kind, "__args__", ()))
    return found


# Read by a run, never written.
_INPUT_PATHS = {
    "FileSource.path",
    "FileSource.column_names_file",
    "ScanBaselineConfig.path",
}
# Written by a run or for it: a probe points each of these into its own folder.
_OUTPUT_PATHS = {"QuarantineConfig.output_path", "FileTarget.path"}


def test_every_path_of_the_config_schema_is_known_to_the_probe(tmp_path: Path) -> None:
    fields = _path_fields(PipelineConfig)
    assert fields - _INPUT_PATHS == _OUTPUT_PATHS, (
        "classify a new path field, here and in the probe"
    )
    config = {
        "quarantine": {"enabled": True, "output_path": "/users/q.jsonl"},
        "targets": {"t": {"type": "file", "path": "/users/out.parquet", "format": "parquet"}},
        "sources": {"t": {"type": "file", "path": "/users/in.parquet", "format": "parquet"}},
    }
    scaled = downscale_config(config, 0.5, private_dir=tmp_path)
    assert Path(scaled["quarantine"]["output_path"]).parent == tmp_path
    assert Path(scaled["targets"]["t"]["path"]).parent == tmp_path
    assert scaled["sources"] == config["sources"]
    assert config["targets"]["t"]["path"] == "/users/out.parquet"
