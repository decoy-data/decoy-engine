"""The memory notice of a job with table transforms is priced by what it holds: on the streamed
lane the prepass state and one chunk, on the whole-table route the whole table.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.execution.out_of_core import _budget
from decoy_engine.execution.pipeline._memory_notice import NOTICE_FACTOR
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution import _b6b_support as b6b
from tests.unit.execution import test_table_ops_stream as jobs
from tests.unit.execution.test_memory_notice import Events, _small_machine

ROWS = 200_000
FILTER = [{"op": "filter", "expression": "age >= 18"}]


def _run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int, name: str) -> Any:
    _small_machine(monkeypatch, limit)
    cfg, _ = jobs._job(tmp_path, FILTER, rows=ROWS)
    events = Events()
    sink, _ = b6a.real_sink(tmp_path, name)
    result = jobs._run(
        cfg, b6b.lazy(jobs.cfg_path(cfg)), sink, chunk_size_rows=5_000, progress=events
    )
    return result, events


def _fall_back(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.execution.chunked import _table_ops_route

    monkeypatch.setattr(_table_ops_route, "_blocked", lambda ctx, table: "off")


def _need(events: Events) -> int:
    (notice,) = events.notices()
    return int(dict(notice.reason.context.counts)["need_bytes"])


def test_a_limit_between_the_lane_and_the_whole_table_notices_only_the_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    streamed = tmp_path / "a"
    streamed.mkdir()
    _, events = _run(streamed, monkeypatch, 1, "stream")
    lane = _need(events)
    with monkeypatch.context() as patched:
        _fall_back(patched)
        whole_dir = tmp_path / "b"
        whole_dir.mkdir()
        _, events = _run(whole_dir, patched, 1, "whole")
        whole = _need(events)
    assert lane < whole
    limit = int(NOTICE_FACTOR * (lane + whole) / 2)
    assert _budget.detect_effective_memory_bytes() is not None

    for name in ("c", "d"):
        (tmp_path / name).mkdir()
    result, events = _run(tmp_path / "c", monkeypatch, limit, "quiet")
    assert result.quality_metrics["table_ops"] == {"lane": "stream"}
    assert events.notices() == []

    _fall_back(monkeypatch)
    result, events = _run(tmp_path / "d", monkeypatch, limit, "told")
    assert result.quality_metrics["table_ops"]["lane"] == "full_frame"
    assert len(events.notices()) == 1


def test_a_plan_without_a_sink_calls_its_notice_provisional(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution import explain_pipeline
    from tests.unit.execution import _auto_chunk_support as support

    _small_machine(monkeypatch, 1)
    cfg, _ = jobs._job(tmp_path, FILTER, rows=ROWS)
    source = {jobs.TABLE: b6b.lazy(jobs.cfg_path(cfg))}
    sink, _ = b6a.real_sink(tmp_path, "out")
    kwargs = {"auto_chunk_threshold_rows": jobs.THRESHOLD, "chunk_size_rows": 5_000}

    for given in (None, sink):
        plan = explain_pipeline(
            cfg, source, sink=given, engine_version=support.ENGINE_VERSION, **kwargs
        )

        assert plan.memory_notice_due is True
        assert plan.memory_notice_provisional is True
