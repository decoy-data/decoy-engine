"""A mask that writes a typed value back the way the source spelled it left the value unchanged,
on every route that publishes through a sink or holds its outputs. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _mask
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import (
    MASKS,
    _config,
    _failed,
    _texts,
)

ROUTES: dict[str, dict[str, Any]] = {
    "full-frame": {
        "execution_mode": "full_frame",
        "auto_chunk": False,
        "tuning": RunTuning(unified_slice=False),
    },
    "chunked": {"execution_mode": "stream", "chunk_size_rows": 7},
    "mixed": {"auto_chunk_threshold_rows": 10, "chunk_size_rows": 7},
    "out-of-core": {"execution_mode": "out_of_core"},
    "sequential": {"execution_mode": "sequential"},
}


def _job(folder: Path, route: str, texts: dict[str, list[str]]) -> dict[str, Any]:
    # Out of core takes no strategy with row errors, so that route runs without the date column.
    if route == "out-of-core":
        texts = {k: v for k, v in texts.items() if k != "d"}
        config = _config(folder, texts, masks={k: v for k, v in MASKS.items() if k != "d"})
    else:
        config = _config(folder, texts)
    if route in ("out-of-core", "sequential"):
        # Both routes take only a job with linked tables.
        (folder / "c.csv").write_text("ref\n" + "".join(f"{k}\n" for k in texts["s"]))
        config["sources"]["c"] = {**config["sources"]["t"], "path": str(folder / "c.csv")}
        ref = {"name": "ref", "strategy": "hash", "namespace": "s"}
        config["tables"].append({"name": "c", "columns": [ref]})
        config["targets"]["c"] = {"type": "file", "format": "parquet", "path": "/dev/null.c"}
        config["relationships"] = [
            {
                "parent": {"table": "t", "columns": ["s"]},
                "children": [{"table": "c", "columns": ["ref"]}],
                "orphan_policy": "fail",
                "namespace": "s",
            }
        ]
        return PipelineConfig.model_validate(config).model_dump()
    if route != "mixed":
        return config
    config["tables"].append(
        {
            "name": "g",
            "row_count": 5,
            "generate_columns": [{"name": "k", "type": "sequence", "start": 1}],
        }
    )
    config["targets"]["g"] = {"type": "file", "format": "parquet", "path": "/dev/null.g"}
    return PipelineConfig.model_validate(config).model_dump()


def _run(folder: Path, route: str, *, sink: bool = True, **extra: Any) -> Any:
    config = _job(folder, route, _texts())
    found = profile_descriptors(config)
    sources = {n: build_lazy_source(n, d) for n, d in found.items()}
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(folder / "out")
    # The leak is a stubbed Python handler; the compiled lane would not call it.
    with without_companion():
        return run_pipeline(config, sources, engine_version="spelling", **knobs, **extra)


def _repadded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The mask of `n` writes each typed integer back zero-padded, as the source had it."""
    real = HashStrategyHandler.run

    def run(self: Any, df: Any, name: str, plan: Any, ctx: Any) -> Any:
        if name != "n":
            return real(self, df, name, plan, ctx)
        text = [None if pd.isna(v) else f"{int(v):06d}" for v in df[name]]
        return df.assign(**{name: pd.Series(text, index=df.index, dtype=object)}), []

    monkeypatch.setattr(HashStrategyHandler, "run", run)
    # Out of core masks without the handlers.
    real_column = _mask.mask_column

    def column(values: Any, seed: Any, mask_key: bytes, **kwargs: Any) -> Any:
        if kwargs.get("column") != "n":
            return real_column(values, seed, mask_key, **kwargs)
        return pa.array(
            [None if v is None else f"{v:06d}" for v in values.to_pylist()], pa.string()
        )

    monkeypatch.setattr(_mask, "mask_column", column)


@pytest.mark.parametrize("route", ROUTES)
def test_a_value_written_as_the_source_spelled_it_blocks(
    route: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repadded(monkeypatch)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(tmp_path, route)

    assert _failed(blocked.value.report) == {"n"}
    assert not list((tmp_path / "out").glob("*.parquet"))


@pytest.mark.parametrize("route", ROUTES)
def test_the_same_job_masked_publishes(route: str, tmp_path: Path) -> None:
    result = _run(tmp_path, route)

    assert not result.quality_metrics["post_scan_integrity"]["verdict"]["blocking"]
