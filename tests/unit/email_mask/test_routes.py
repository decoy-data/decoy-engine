"""`email_mask` across routes: native declines, chunked refusals, and one FK job."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning, run_mask_pipeline_chunked
from decoy_engine.execution._chunked_fk_vocab import CHUNK_SAFE_STRATEGIES
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution.native._requirements import (
    NATIVE_KERNEL_STRATEGIES,
    NATIVE_POOL_STRATEGIES,
)
from decoy_engine.execution.native._route_decline_codes import KERNEL_LESS_FAMILY
from decoy_engine.execution.out_of_core import _compat
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.email_mask import _run as r

VALUES = ["alice@acme.com", None, "Bob@Gmail.com", "bad", "alice@acme.com"] * 3


def test_email_mask_has_a_python_handler_only() -> None:
    assert "email_mask" not in OPERATORS
    assert "email_mask" not in CHUNK_SAFE_STRATEGIES
    assert "email_mask" not in _compat._SUPPORTED_WORK_STRATEGIES
    assert "email_mask" not in NATIVE_KERNEL_STRATEGIES | NATIVE_POOL_STRATEGIES
    assert KERNEL_LESS_FAMILY["email_mask"].value == "kernel_less_per_row_text"


@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_every_single_table_route_that_runs_writes_the_same_bytes(
    keep: str, tmp_path: Path
) -> None:
    reference = r.run_single(VALUES, tmp_path, keep, tuning=RunTuning(unified_slice=False))
    assert r.run_single(VALUES, tmp_path, keep) == reference
    assert (
        r.run_single(VALUES, tmp_path, keep, auto_chunk=True, auto_chunk_threshold_rows=1)
        == reference
    )


def test_the_unified_slice_records_the_family_code(tmp_path: Path) -> None:
    cfg, source = r.single_table(VALUES, tmp_path)
    result = run_pipeline(
        cfg, sources={"t": source}, engine_version=r.ENGINE_VERSION, auto_chunk=False
    )
    assert "kernel_less_per_row_text" in repr(result.quality_metrics)


def test_forced_out_of_core_and_stream_are_refused(tmp_path: Path) -> None:
    cfg, source = r.single_table(VALUES, tmp_path)
    for mode, code in (
        ("out_of_core", "no_relationships"),
        ("stream", "streaming_unavailable"),
    ):
        with pytest.raises((ConfigError, ExecutionError)) as caught:
            run_pipeline(
                cfg, sources={"t": source}, engine_version=r.ENGINE_VERSION, execution_mode=mode
            )
        assert code in f"{getattr(caught.value, 'code', '')} {caught.value}"


def test_the_chunked_entry_refuses(tmp_path: Path) -> None:
    cfg, source = r.single_table(VALUES, tmp_path)
    chunks = [source.slice(i, 4) for i in range(0, source.num_rows, 4)]
    with pytest.raises(Exception) as caught:
        list(
            run_mask_pipeline_chunked(
                cfg,
                iter(chunks),
                table="t",
                engine_version=r.ENGINE_VERSION,
                source_schema=source.schema,
                key_provider=THROWAWAY_KEY_PROVIDER,
            )
        )
    assert "strategy_not_chunk_safe" in str(getattr(caught.value, "code", caught.value))


def _fk_job(tmp_path: Path, keep: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    keys = [f"user{i}@acme.com" for i in range(12)]
    parent = pa.table({"email": pa.array(keys), "contact": pa.array(keys[::-1])})
    child = pa.table(
        {"owner": pa.array(keys[::-1] + keys[:3]), "cc": pa.array(keys[::-1] + keys[:3])}
    )
    sources = {"parent": parent, "child": child}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            name: {
                "type": "file",
                "format": "parquet",
                "path": r.write(table, tmp_path / f"{name}.parquet"),
            }
            for name, table in sources.items()
        },
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{name}.out")}
            for name in sources
        },
        "tables": [
            {"name": "parent", "columns": [r.column(keep), r.column(keep, "contact")]},
            {"name": "child", "columns": [r.column(keep, "owner"), r.column(keep, "cc")]},
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["email"]},
                "children": [{"table": "child", "columns": ["owner"]}],
                "orphan_policy": "remap",
                "namespace": r.NAMESPACE,
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), sources


@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_an_fk_job_masks_key_and_payload_alike(keep: str, tmp_path: Path) -> None:
    cfg, sources = _fk_job(tmp_path, keep)

    def run(mode: str) -> Any:
        return run_pipeline(
            cfg, sources=sources, engine_version=r.ENGINE_VERSION, execution_mode=mode
        )

    full, seq = run("full_frame"), run("sequential")
    assert seq.quality_metrics["execution"]["execution_mode"] == "sequential"
    for name in ("parent", "child"):
        assert full.outputs[name].equals(seq.outputs[name])
    parent = dict(
        zip(
            sources["parent"]["email"].to_pylist(),
            full.outputs["parent"]["email"].to_pylist(),
            strict=True,
        )
    )
    want = [parent[v] for v in sources["child"]["owner"].to_pylist()]
    assert full.outputs["child"]["owner"].to_pylist() == want
    assert full.outputs["child"]["cc"].to_pylist() == want
    with pytest.raises(ConfigError, match="out_of_core_parent_strategy_unsupported"):
        run("out_of_core")


def test_forced_out_of_core_refuses_the_strategy_on_a_payload_column(tmp_path: Path) -> None:
    cfg, sources = _fk_job(tmp_path, "domain")
    for table, column in (("parent", "email"), ("child", "owner")):
        entry = next(t for t in cfg["tables"] if t["name"] == table)["columns"][0]
        assert entry["name"] == column
        entry.update(strategy="hash", provider_config={})
    with pytest.raises(ConfigError, match="out_of_core_strategy_unsupported"):
        run_pipeline(
            cfg, sources=sources, engine_version=r.ENGINE_VERSION, execution_mode="out_of_core"
        )
