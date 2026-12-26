"""T10, T14, T14c, T15: `email_mask` across the execution routes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import ConfigError
from decoy_engine.execution import RunTuning, run_mask_pipeline_chunked
from decoy_engine.execution._chunked_fk_vocab import CHUNK_SAFE_STRATEGIES
from decoy_engine.execution._errors import ExecutionError, StrategyError
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._strategies._email_mask._handler import EmailMaskStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.native._requirements import (
    NATIVE_KERNEL_STRATEGIES,
    NATIVE_POOL_STRATEGIES,
)
from decoy_engine.execution.native._route_decline_codes import KERNEL_LESS_FAMILY
from decoy_engine.execution.out_of_core import _compat
from decoy_engine.plan import PlanCompileError
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.email_mask import _run as r

VALUES = ["alice@acme.com", None, "Bob@Gmail.com", "bad", "alice@acme.com"] * 3


def test_email_mask_has_a_python_handler_and_is_chunk_safe() -> None:
    assert "email_mask" not in OPERATORS
    assert "email_mask" in CHUNK_SAFE_STRATEGIES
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


def test_forced_out_of_core_is_refused_on_a_single_table(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no_relationships"):
        r.run_single(VALUES, tmp_path, execution_mode="out_of_core")


def _chunks(source: pa.Table, size: int) -> list[pa.Table]:
    return [source.slice(i, size) for i in range(0, source.num_rows, size)]


def _malformed(warnings: Any) -> int:
    return sum(w.detail["malformed_count"] for w in warnings if w.code.startswith("email_mask"))


@pytest.mark.parametrize("size", [1, 2, 7, len(VALUES)])
@pytest.mark.parametrize("keep", ["domain", "domain_class"])
def test_every_chunked_route_writes_the_whole_frame_bytes(
    keep: str, size: int, tmp_path: Path
) -> None:
    cfg, source = r.single_table(VALUES, tmp_path, keep)

    def run(**options: Any) -> Any:
        options.setdefault("auto_chunk", False)
        return run_pipeline(cfg, sources={"t": source}, engine_version=r.ENGINE_VERSION, **options)

    whole = run(execution_mode="full_frame")
    chunked = run(auto_chunk=True, auto_chunk_threshold_rows=1, chunk_size_rows=size)
    assert chunked.outputs["t"].equals(whole.outputs["t"])
    target = tmp_path / "out"
    streamed = run_pipeline(
        cfg,
        sources={"t": LazySource(Path(cfg["sources"]["t"]["path"]))},
        sink=ParquetTransactionalSink(target),
        engine_version=r.ENGINE_VERSION,
        execution_mode="stream",
        chunk_size_rows=size,
    )
    assert pq.read_table(target / "t.parquet").equals(whole.outputs["t"])
    # The lane reports equal per-chunk warnings once, so its total is not the run's count.
    for result in (chunked, streamed):
        assert 1 <= _malformed(result.warnings) <= _malformed(whole.warnings) == 3
    per_chunk: list[Any] = []
    direct = list(
        run_mask_pipeline_chunked(
            cfg,
            iter(_chunks(source, size)),
            table="t",
            engine_version=r.ENGINE_VERSION,
            source_schema=source.schema,
            key_provider=THROWAWAY_KEY_PROVIDER,
            chunk_result_sink=per_chunk,
        )
    )
    assert sum(_malformed(result.warnings) for result in per_chunk) == 3
    native = list(
        run_mask_chunked(
            cfg,
            iter(_chunks(source, size)),
            table="t",
            engine_version=r.ENGINE_VERSION,
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )
    want = run(execution_mode="full_frame", key_provider=THROWAWAY_KEY_PROVIDER).outputs["t"]
    for outputs in (direct, native):
        # Read cell by cell: a chunk of only nulls has the null type on these two entries.
        cells = [v for chunk in outputs for v in chunk.column("email").to_pylist()]
        assert cells == want.column("email").to_pylist()


def test_non_text_cell_in_a_later_chunk_fails_and_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, source = r.single_table(VALUES, tmp_path)
    real = EmailMaskStrategyHandler.run
    calls: list[int] = []

    def third_chunk_holds_an_integer(self: Any, df: Any, column: str, *args: Any) -> Any:
        calls.append(len(df))
        if len(calls) == 3:
            df = df.astype(object)
            df.iloc[0, df.columns.get_loc(column)] = 7
        return real(self, df, column, *args)

    monkeypatch.setattr(EmailMaskStrategyHandler, "run", third_chunk_holds_an_integer)
    target = tmp_path / "out"
    with pytest.raises(StrategyError) as caught:
        run_pipeline(
            cfg,
            sources={"t": LazySource(Path(cfg["sources"]["t"]["path"]))},
            sink=ParquetTransactionalSink(target),
            engine_version=r.ENGINE_VERSION,
            execution_mode="stream",
            chunk_size_rows=4,
        )
    assert caught.value.code == "email_mask_requires_text"
    assert len(calls) == 3
    assert not [p for p in target.rglob("*") if p.is_file()]


def test_a_chunk_of_another_type_stops_the_direct_entry(tmp_path: Path) -> None:
    cfg, source = r.single_table(VALUES, tmp_path)
    other = pa.table({"email": pa.array([7], type=pa.int64())})
    with pytest.raises(StrategyError) as caught:
        list(
            run_mask_pipeline_chunked(
                cfg,
                iter([source, source, other]),
                table="t",
                engine_version=r.ENGINE_VERSION,
                source_schema=source.schema,
                key_provider=THROWAWAY_KEY_PROVIDER,
            )
        )
    assert caught.value.code == "email_mask_requires_text"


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


def test_the_chunked_relationship_gate_declines_an_email_mask_edge(tmp_path: Path) -> None:
    cfg, sources = _fk_job(tmp_path, "domain")

    def run(**options: Any) -> Any:
        return run_pipeline(cfg, sources=sources, engine_version=r.ENGINE_VERSION, **options)

    auto = run(auto_chunk=True, auto_chunk_threshold_rows=1, chunk_size_rows=4)
    sequential = run(execution_mode="sequential")
    for name in sources:
        assert auto.outputs[name].equals(sequential.outputs[name])
    with pytest.raises(ExecutionError) as caught:
        run(execution_mode="stream")
    assert caught.value.code == "streaming_unavailable"
    for entry in (run_mask_pipeline_chunked, run_mask_chunked):
        schema = {"source_schema": sources["child"].schema} if entry is not run_mask_chunked else {}
        with pytest.raises(PlanCompileError) as refused:
            list(
                entry(
                    cfg,
                    iter([sources["child"]]),
                    table="child",
                    engine_version=r.ENGINE_VERSION,
                    key_provider=THROWAWAY_KEY_PROVIDER,
                    **schema,
                )
            )
        assert refused.value.code == "chunked_fk_parent_strategy_not_self_mask_safe"


def test_stream_masks_a_payload_column_beside_hash_keys(tmp_path: Path) -> None:
    cfg, sources = _fk_job(tmp_path, "domain")
    for table, column in (("parent", "email"), ("child", "owner")):
        entry = next(t for t in cfg["tables"] if t["name"] == table)["columns"][0]
        assert entry["name"] == column
        entry.update(strategy="hash", provider_config={}, dtype="string")
    target = tmp_path / "out"
    run_pipeline(
        cfg,
        sources={n: LazySource(Path(cfg["sources"][n]["path"])) for n in sources},
        sink=ParquetTransactionalSink(target),
        engine_version=r.ENGINE_VERSION,
        execution_mode="stream",
        chunk_size_rows=4,
    )
    whole = run_pipeline(
        cfg, sources=sources, engine_version=r.ENGINE_VERSION, execution_mode="full_frame"
    )
    for name in sources:
        assert (
            pq.read_table(target / f"{name}.parquet").to_pylist() == whole.outputs[name].to_pylist()
        )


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
