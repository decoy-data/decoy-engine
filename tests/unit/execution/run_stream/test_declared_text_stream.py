"""A job whose declared columns are all text streams its output.

A text value cannot fail by value, so no row is refused, set aside or quarantined after others
were written. Every other declared type keeps the output resident, as before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline, stream_precheck
from decoy_engine.io import PANDAS_DEFAULT_NA_VALUES
from decoy_engine.profile import build_lazy_source
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution.run_stream import _support as rs

TEXT: dict[str, Any] = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
SENTINEL = {"id": "sentinel/exact/v1", "values": ["NA"]}
WORDS = [w for w in PANDAS_DEFAULT_NA_VALUES if w]
CELLS = [*WORDS, "", "x", "yy"] * 3
CHUNK = 7


def _csv(path: Path, header: str, rows: list[str]) -> str:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return str(path)


def _config(folder: Path, extra: dict[str, Any], cells: list[str] = CELLS) -> dict[str, Any]:
    path = _csv(folder / "t.csv", "id,k,r,h", [f"{i},{c},{c},{c}" for i, c in enumerate(cells)])
    declared = {**TEXT, **extra}
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "k", "strategy": "passthrough", **declared},
        {"name": "r", "strategy": "redact", **declared},
        {"name": "h", "strategy": "truncate", "provider_config": {"length": 2}, **declared},
    ]
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": path}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _lazy(cfg: dict[str, Any]) -> dict[str, Any]:
    return {n: build_lazy_source(n, d) for n, d in profile_descriptors(cfg).items()}


def _run(cfg: dict[str, Any], **knobs: Any) -> Any:
    return run_pipeline(cfg, _lazy(cfg), engine_version=rs.ENGINE_VERSION, **knobs)


def _resident(cfg: dict[str, Any]) -> Any:
    return _run(
        cfg,
        execution_mode="full_frame",
        auto_chunk=False,
        tuning=RunTuning(unified_slice=False),
    )


def _streamed(cfg: dict[str, Any], sink: Any, **knobs: Any) -> Any:
    return _run(cfg, sink=sink, execution_mode="stream", chunk_size_rows=CHUNK, **knobs)


def _counts(result: Any) -> Any:
    return result.quality_metrics["declared_casting"]["by_table"].get("t", {}).get("by_column", {})


@pytest.mark.parametrize(
    "extra",
    [{}, {"sentinel_to_null": SENTINEL}, {"error_policy": "null"}],
    ids=["plain", "sentinel", "null-policy"],
)
def test_text_declarations_stream_the_same_values_and_counts(
    extra: dict[str, Any], tmp_path: Path
) -> None:
    cfg = _config(tmp_path, extra)
    assert stream_precheck(cfg) is None
    sink, target = rs.real_sink(tmp_path)
    result = _streamed(cfg, sink)

    assert result.outputs == {}
    assert result.quality_metrics["auto_chunk"]["output"]["mode"] == "streamed"
    assert result.quality_metrics["auto_chunk"]["input"]["mode"] == "lazy"
    written = pq.read_table(target / "t.parquet")
    whole = _resident(cfg)
    expected = whole.outputs["t"]
    assert written.to_pydict() == expected.to_pydict()
    assert _counts(result) == _counts(whole)
    assert len(sink.batches["t"]) > 3  # more than one chunk really went through the sink


@pytest.mark.parametrize(
    "extra",
    [
        {"logical_type": "decimal", "parse_format": {"id": "decimal/plain/v1"}},
        {"logical_type": "integer", "error_policy": "quarantine"},
        {"error_policy": "quarantine"},
        {"output_format": {"id": "string/exact/v1"}},
    ],
    ids=["decimal", "integer-quarantine", "quarantine", "output-format"],
)
def test_other_declarations_still_keep_the_output_resident(extra: dict[str, Any]) -> None:
    declared = {**TEXT, **extra}
    column = {"name": "v", "strategy": "passthrough", **declared}
    assert stream_precheck({"tables": [{"name": "t", "columns": [column]}]}) is not None


def test_one_other_type_keeps_the_whole_job_resident() -> None:
    columns = [
        {"name": "v", "strategy": "passthrough", **TEXT},
        {"name": "n", "strategy": "passthrough", "logical_type": "decimal"},
    ]
    assert stream_precheck({"tables": [{"name": "t", "columns": columns}]}) is not None


def test_a_fault_in_a_late_chunk_publishes_nothing(tmp_path: Path) -> None:
    cfg = _config(tmp_path, {})
    seen = []

    def fail_late(table: str, batch: pa.RecordBatch) -> None:
        seen.append(batch.num_rows)
        if len(seen) == 4:
            raise OSError("stopped late")

    target = tmp_path / "out"
    sink = b6a.RecordingSink(rs.engine_sink(tmp_path)[0], on_batch=fail_late)
    with pytest.raises(OSError, match="stopped late"):
        _streamed(cfg, sink)
    assert ("commit",) not in sink.calls and ("abort",) in sink.calls
    assert not list(target.glob("*.parquet"))


@pytest.mark.parametrize("mode", ["sequential", "out_of_core"])
def test_linked_tables_with_text_columns_reach_the_sink(mode: str, tmp_path: Path) -> None:
    keys = [f"C{i}" for i in range(40)]
    parent = _csv(
        tmp_path / "p.csv", "id,note", [f"{k},{CELLS[i % len(CELLS)]}" for i, k in enumerate(keys)]
    )
    child = _csv(
        tmp_path / "c.csv",
        "pid,word",
        [f"{keys[i % 40]},{CELLS[i % len(CELLS)]}" for i in range(90)],
    )
    declared = {**TEXT, "sentinel_to_null": SENTINEL}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            n: {"type": "file", "format": "csv", "has_header": True, "path": p}
            for n, p in (("p", parent), ("c", child))
        },
        "tables": [
            {
                "name": "p",
                "columns": [
                    {"name": "id", "strategy": "hash", "namespace": "k"},
                    {"name": "note", "strategy": "passthrough", **declared},
                ],
            },
            {
                "name": "c",
                "columns": [
                    {"name": "pid", "strategy": "hash", "namespace": "k"},
                    {"name": "word", "strategy": "redact", **declared},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "fail",
                "namespace": "k",
            }
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in ("p", "c")
        },
    }
    cfg = PipelineConfig.model_validate(raw).model_dump()
    sink, target = rs.real_sink(tmp_path)
    result = _run(cfg, sink=sink, execution_mode=mode)
    whole = _resident(cfg)

    assert result.outputs == {}
    assert sink.count("write_batches") + sink.count("write") >= 2  # sequential writes whole tables
    for name in ("p", "c"):
        got = pq.read_table(target / f"{name}.parquet")
        assert got.to_pydict() == whole.outputs[name].to_pydict()
    assert (
        result.quality_metrics["declared_casting"]["by_table"]
        == whole.quality_metrics["declared_casting"]["by_table"]
    )
