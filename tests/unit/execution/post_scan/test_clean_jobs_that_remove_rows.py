"""A clean job publishes when the run removes rows for each reason it can: set aside at cast, set
aside at mask, a validator, a subset, and a generated table beside a mask table. All values are
made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import LazySource, build_lazy_source
from tests.acceptance.test_f06_route_parity import _runtime
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution import _subset_run_support as subset_sup
from tests.unit.execution._transform_testkit import single_table_config
from tests.unit.execution.post_scan import test_gate_identity_rows as identity
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job, _texts


def _clean(result: Any) -> None:
    report = result.quality_metrics["post_scan_integrity"]
    assert report.get("pass_failed_with") is None and not report["verdict"]["blocking"]


def _linked(config: dict[str, Any], folder: Path) -> dict[str, Any]:
    """`config` with a child table that names the parent's `s`, so the sequential route takes it."""
    (folder / "c.csv").write_text("ref\n" + "".join(f"name{i}\n" for i in range(identity.ROWS)))
    config["sources"]["c"] = {**config["sources"]["t"], "path": str(folder / "c.csv")}
    config["tables"].append(
        {"name": "c", "columns": [{"name": "ref", "strategy": "hash", "namespace": "s"}]}
    )
    config["targets"]["c"] = {"type": "file", "format": "parquet", "path": "/dev/null.c"}
    config["relationships"] = [
        {
            "parent": {"table": "t", "columns": ["s"]},
            "children": [{"table": "c", "columns": ["ref"]}],
            "orphan_policy": "preserve",
            "namespace": "s",
        }
    ]
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_rows_set_aside_at_cast_and_at_mask_publish_the_survivors(
    sink: bool, tmp_path: Path
) -> None:
    config = identity._job(tmp_path, "resident")
    knobs = dict(identity.WAYS["resident"])
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")

    result = run_pipeline(
        config,
        sources,
        engine_version="removals",
        quarantine_runtime=_runtime(tmp_path / "protected"),
        **knobs,
    )

    _clean(result)


def test_rows_a_validator_sets_aside_publish_the_survivors(tmp_path: Path) -> None:
    table = pa.table({"s": [f"secret{i}" for i in range(12)], "v": ["ok"] * 10 + ["bad", "bad"]})
    config = single_table_config(
        tmp_path,
        table,
        columns=[
            {"name": "s", "strategy": "hash", "namespace": "s"},
            {"name": "v", "strategy": "passthrough"},
        ],
    )
    config["post_scan"] = {"integrity": True}
    config["quarantine"] = {
        "enabled": True,
        "output_path": str(tmp_path / "quarantine.jsonl"),
        "triggers": ["validation_fail"],
    }
    config["validators"] = [
        {"name": "regex_match", "columns": {"t": ["v"]}, "params": {"pattern": "^ok$"}}
    ]

    result = run_pipeline(config, {"t": table}, engine_version="removals")

    _clean(result)
    assert result.outputs["t"].num_rows == 10


@pytest.mark.parametrize("mode", ["full_frame", "sequential"])
def test_a_subset_job_publishes(mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(subset_sup.VAR, "ab" * 32)
    config, _, lazy = subset_sup.job(tmp_path)
    config["post_scan"] = {"integrity": True}

    result = run_pipeline(config, lazy, engine_version="removals", execution_mode=mode)

    _clean(result)


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_generated_table_beside_a_mask_table_publishes(sink: bool, tmp_path: Path) -> None:
    config = _job(tmp_path, "mixed", _texts())
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs = dict(ROUTES["mixed"])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")

    result = run_pipeline(config, sources, engine_version="removals", **knobs)

    _clean(result)
    if not sink:
        assert "g" in result.outputs


def test_a_narrowed_stream_run_publishes(tmp_path: Path) -> None:
    config, resident = mt.build_job(
        tmp_path,
        {
            "a": (mt.std_columns("ns_a"), mt.string_table(12, "a")),
            "b": (mt.std_columns("ns_b"), mt.string_table(12, "b")),
        },
    )
    config["post_scan"] = {"integrity": True}
    lazy = {"a": LazySource(tmp_path / "a.parquet")}

    result = run_pipeline(
        config,
        lazy,
        engine_version="removals",
        execution_mode="stream",
        stream_tables=frozenset({"a"}),
        chunk_size_rows=5,
        sink=ParquetTransactionalSink(tmp_path / "out"),
    )

    _clean(result)
    assert resident.keys() == {"a", "b"}


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
def test_a_row_error_set_aside_at_mask_publishes_on_the_sequential_route(
    sink: bool, tmp_path: Path
) -> None:
    rows = identity.ROWS
    dates = [f"2020-01-{1 + i % 28:02d}" for i in range(rows)]
    dates[7] = "not-a-date"
    lines = ["s,d", *(f"name{i},{dates[i]}" for i in range(rows))]
    (tmp_path / "t.csv").write_text("\n".join(lines) + "\n")
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "quarantine": {
            "enabled": True,
            "output_path": str(tmp_path / "q.jsonl"),
            "triggers": ["format_error"],
        },
        "sources": {
            "t": {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / "t.csv"),
            }
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "s", "strategy": "hash", "namespace": "s"},
                    {
                        "name": "d",
                        "strategy": "date_shift",
                        "namespace": "d",
                        "provider_config": {
                            "min_days": 1,
                            "max_days": 9,
                            "date_format": "%Y-%m-%d",
                        },
                    },
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    config = _linked(PipelineConfig.model_validate(config).model_dump(), tmp_path)
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs: dict[str, Any] = {"execution_mode": "sequential"}
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")

    result = run_pipeline(config, sources, engine_version="removals", **knobs)

    _clean(result)
    if not sink:
        assert result.outputs["t"].num_rows == rows - 1
