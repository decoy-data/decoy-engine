"""The memory notice of a job with table transforms carries the price of the route that runs: on
the streamed lane the prepass state or one chunk plus what the prepass kept, on the whole-table
route the whole table. One line goes to the user either way.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import DecoyError
from decoy_engine.execution import explain_pipeline
from decoy_engine.execution._mem_estimate import (
    ColumnSizeSpec,
    TableSizeSpec,
    estimate_peak_bytes,
)
from decoy_engine.execution.pipeline._memory_notice import NOTICE_FACTOR
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution import _b6b_support as b6b
from tests.unit.execution import test_table_ops_stream as jobs
from tests.unit.execution.test_memory_notice import GIB, Events, _small_machine

ROWS = 200_000
CHUNK = 5_000
SUFFIX = "x" * 500
# Every string column has one width, so a sampled average length is the exact one.
WIDTHS = {"k": 7, "first": 4, "last": 3}


def _table() -> pa.Table:
    return pa.table(
        {
            "k": pa.array([f"K{i:06d}" for i in range(ROWS)]),
            "age": pa.array([i * 7 % 90 for i in range(ROWS)]),
            "first": pa.array([f"f{i % 400:03d}" for i in range(ROWS)]),
            "last": pa.array([f"l{i % 13:02d}" for i in range(ROWS)]),
        }
    )


def _price(columns: list[str], rows: int) -> int:
    """The size model's whole-frame peak for these columns of the source at `rows` rows."""
    specs = tuple(
        ColumnSizeSpec(name=name, dtype="int64")
        if name == "age"
        else ColumnSizeSpec(name=name, dtype="object", string_width_bytes=WIDTHS[name])
        for name in columns
    )
    found = estimate_peak_bytes([TableSizeSpec("t", rows, specs)], "full_frame")
    return found.estimated_bytes


def _whole() -> int:
    return _price(["k", "age", "first", "last"], ROWS)


def _job(tmp_path: Path, transforms: list) -> dict:
    path = b6b.write(_table(), tmp_path / "in.parquet")
    columns = [
        support.hash_col("k", "ids"),
        support.pass_col("age"),
        support.truncate_col("first"),
        support.redact_col("last"),
    ]
    # A column made from a masked one needs its own rule.
    columns += [support.pass_col(op["column"]) for op in transforms if op["op"] == "derive"]
    return jobs._config(path, transforms, columns)


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transforms: list, limit: int, name: str
) -> tuple[Any, Events]:
    _small_machine(monkeypatch, limit)
    folder = tmp_path / name
    folder.mkdir()
    cfg = _job(folder, transforms)
    events = Events()
    sink, _ = b6a.real_sink(folder, "out")
    result = jobs._run(
        cfg, b6b.lazy(jobs.cfg_path(cfg)), sink, chunk_size_rows=CHUNK, progress=events
    )
    return result, events


def _line(events: Events) -> int:
    (notice,) = events.notices()
    return int(dict(notice.reason.context.counts)["need_bytes"])


def _record(result: Any) -> int:
    return result.quality_metrics["memory_notice"]["need_bytes"]


def test_a_lane_whose_derived_column_costs_most_records_what_it_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transforms = [{"op": "derive", "column": "long", "expression": f"first + '{SUFFIX}'"}]
    derived = pa.table({"long": pa.array([f"f{i % 400:03d}{SUFFIX}" for i in range(ROWS)])})
    prepass = _price(["first"], ROWS)
    lane = 8 * ROWS + derived.nbytes + _price(["k", "age", "first", "last"], CHUNK)
    assert prepass < lane

    result, events = _run(tmp_path, monkeypatch, transforms, 1, "run")

    assert result.quality_metrics["table_ops"] == {"lane": "stream"}
    assert _line(events) == prepass  # sent before the prepass took the memory
    assert _record(result) == lane


def test_a_late_decline_records_the_whole_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transforms = [{"op": "filter", "expression": "age > 1000"}]

    result, events = _run(tmp_path, monkeypatch, transforms, 1, "run")

    assert result.quality_metrics["table_ops"] == {"lane": "full_frame", "reason": "no_rows_left"}
    assert _line(events) == _price(["age"], ROWS)
    assert _record(result) == _whole()


def test_a_limit_between_the_lane_and_the_whole_table_notices_only_the_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.chunked import _table_ops_route

    transforms = [{"op": "filter", "expression": "age >= 18"}]
    lane = _price(["age"], ROWS)  # the prepass is this lane's largest part
    assert lane < _whole()
    limit = int(NOTICE_FACTOR * (lane + _whole()) / 2)

    result, events = _run(tmp_path, monkeypatch, transforms, limit, "lane")
    assert result.quality_metrics["table_ops"] == {"lane": "stream"}
    assert events.notices() == []

    monkeypatch.setattr(_table_ops_route, "_blocked", lambda ctx, table: "off")
    result, events = _run(tmp_path, monkeypatch, transforms, limit, "whole")
    assert result.quality_metrics["table_ops"]["lane"] == "full_frame"
    assert _line(events) == _whole()


@pytest.mark.parametrize(
    ("sink_given", "auto_chunk", "limit", "provisional"),
    [
        (True, True, 1, True),
        (True, True, 64 * GIB, True),  # a lane that may cost more: never a final "no notice"
        (False, True, 1, True),
        (False, False, 1, False),  # a sink cannot open a lane that chunking is off for
        (False, False, 64 * GIB, False),
    ],
)
def test_when_a_plan_calls_its_notice_provisional(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sink_given: bool,
    auto_chunk: bool,
    limit: int,
    provisional: bool,
) -> None:
    _small_machine(monkeypatch, limit)
    cfg = _job(tmp_path, [{"op": "filter", "expression": "age >= 18"}])
    sink, _ = b6a.real_sink(tmp_path, "out")

    plan = explain_pipeline(
        cfg,
        {jobs.TABLE: b6b.lazy(jobs.cfg_path(cfg))},
        sink=sink if sink_given else None,
        engine_version=support.ENGINE_VERSION,
        auto_chunk=auto_chunk,
        auto_chunk_threshold_rows=jobs.THRESHOLD,
        chunk_size_rows=CHUNK,
    )

    assert plan.memory_notice_due is (limit == 1)
    assert plan.memory_notice_provisional is provisional


@pytest.mark.parametrize("sink_given", [True, False])
@pytest.mark.parametrize(
    "op", [{"op": "sort", "by": ["age"]}, {"op": "dedupe"}], ids=["sort", "dedupe_all"]
)
def test_a_plan_offers_no_lane_the_config_alone_rules_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sink_given: bool, op: dict
) -> None:
    _small_machine(monkeypatch, 1)
    cfg = _job(tmp_path, [op])
    sink, _ = b6a.real_sink(tmp_path, "out")

    plan = explain_pipeline(
        cfg,
        {jobs.TABLE: b6b.lazy(jobs.cfg_path(cfg))},
        sink=sink if sink_given else None,
        engine_version=support.ENGINE_VERSION,
        auto_chunk_threshold_rows=jobs.THRESHOLD,
        chunk_size_rows=CHUNK,
    )

    assert plan.probe_required is False
    assert "table_ops" not in plan.rejections
    assert plan.memory_notice_provisional is False


def test_a_file_cut_short_at_the_early_notice_is_reported_as_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _small_machine(monkeypatch, 1)
    cfg = _job(tmp_path, [{"op": "filter", "expression": "age >= 18"}])
    path = Path(jobs.cfg_path(cfg))

    class Cut(Events):
        def on_event(self, event: Any) -> None:
            super().on_event(event)
            if self.notices() and path.stat().st_size == size:
                other = path.with_suffix(".cut")
                other.write_bytes(path.read_bytes()[: size // 2])
                other.replace(path)

    size = path.stat().st_size
    events = Cut()
    sink, target = b6a.real_sink(tmp_path, "out")

    with pytest.raises(DecoyError) as info:
        jobs._run(cfg, b6b.lazy(str(path)), sink, chunk_size_rows=CHUNK, progress=events)

    assert info.value.code == "lazy_source_changed"
    assert events.notices() and path.stat().st_size == size // 2
    assert not list(target.rglob("*.parquet"))
