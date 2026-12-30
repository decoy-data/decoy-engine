"""A run reports one `mask` phase for the rows it masked, whichever lane masked them.

The compiled companion changes which lane runs a job, never what the run reports about it: the
run record's phase timings and the telemetry spans are built from these events. A text-only table
takes the resident native lane with or without the companion; a hashed one takes it only with the
companion, so these tests are run in both environments.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import progress, telemetry
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._unified_slice import DECLINE_KEY, QUALITY_METRICS_KEY
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from tests._declared_schema import declare_rest

_TRUNCATE = [{"name": "zip", "strategy": "truncate", "provider_config": {"length": 3}}]
_HASH = [{"name": "key", "strategy": "hash", "namespace": "k"}]
ROWS = 40


def _job(tmp_path: Path, columns: list[dict[str, Any]], tables: dict[str, int]) -> tuple[Any, Any]:
    sources = {}
    for name, rows in tables.items():
        sources[name] = pa.table({"key": [f"id{i}" for i in range(rows)], "zip": ["90210"] * rows})
        pq.write_table(sources[name], tmp_path / f"{name}.parquet")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in tables
        },
        "tables": [{"name": n, "columns": columns} for n in tables],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}_o.parquet")}
            for n in tables
        },
    }
    return PipelineConfig.model_validate(declare_rest(cfg)).model_dump(), sources


def _run(cfg: Any, sources: Any, **kwargs: Any) -> tuple[Any, list[Any], list[Any]]:
    """The result, the `mask` events as (status, table, rows_in, rows_out) and the mask spans."""
    events: list[progress.ProgressEvent] = []
    spans: list[Any] = []
    recorder = telemetry.SpanRecorder(spans.append)

    def sink(event: progress.ProgressEvent) -> None:
        events.append(event)
        recorder.on_event(event)

    result = run_pipeline(
        cfg, sources=sources, engine_version="t", progress=progress.CallbackSink(sink), **kwargs
    )
    recorder.close()
    mask = [
        (e.status, e.table, e.rows_in, e.rows_out)
        for e in events
        if type(e) is progress.PhaseEvent and e.name == "mask"
    ]
    return result, mask, [s for s in spans if s.name == "decoy.phase.mask"]


def _whole_run(rows: int) -> list[tuple[Any, ...]]:
    return [("start", None, rows, None), ("finish", None, None, rows)]


@pytest.mark.parametrize("columns", [_TRUNCATE, _HASH + _TRUNCATE], ids=["text", "keyed"])
def test_one_table_reports_the_same_mask_phase(tmp_path: Path, columns: list[Any]) -> None:
    _result, mask, spans = _run(*_job(tmp_path, columns, {"t": ROWS}))
    assert mask == _whole_run(ROWS)
    assert [s.ok for s in spans] == [True]


def test_the_resident_native_lane_reports_the_phase(tmp_path: Path) -> None:
    result, mask, _spans = _run(*_job(tmp_path, _TRUNCATE, {"t": ROWS}))
    assert result.quality_metrics[QUALITY_METRICS_KEY]["activated"] is True
    assert mask == _whole_run(ROWS)


@pytest.mark.parametrize(
    "failing_step",
    [
        "physical._shadow_coordinator.ShadowCoordinator.run",
        "_unified_slice_evidence.reconstruct_source_shaped_output",
    ],
    ids=["masking", "rebuilding the output"],
)
def test_a_rerouted_slice_still_reports_one_mask_span(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing_step: str
) -> None:
    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise MemoryError

    monkeypatch.setattr(f"decoy_engine.execution.{failing_step}", refuse)
    result, mask, spans = _run(*_job(tmp_path, _TRUNCATE, {"t": ROWS}))
    assert (
        result.quality_metrics[DECLINE_KEY]["code"] == RouteDeclineCode.SLICE_RUNTIME_REROUTE.value
    )
    assert mask == [("start", None, ROWS, None), *_whole_run(ROWS)]
    assert [s.ok for s in spans] == [True]


def test_tables_masked_together_beside_a_chunked_one_report_a_phase(tmp_path: Path) -> None:
    cfg, sources = _job(tmp_path, _TRUNCATE, {"big": ROWS, "small": 5})
    result, mask, _spans = _run(cfg, sources, auto_chunk_threshold_rows=10, chunk_size_rows=10)
    assert set(result.quality_metrics["chunked_route_by_table"]) == {"big"}
    assert mask == [("start", "big", None, None), ("finish", "big", None, ROWS), *_whole_run(5)]
