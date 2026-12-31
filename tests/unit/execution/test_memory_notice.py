"""One notice before a job that holds its data and may not fit, and what carries it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import explain_pipeline, out_of_core, run_pipeline
from decoy_engine.execution.out_of_core import _budget
from decoy_engine.execution.pipeline import _lazy_input
from decoy_engine.profile import build_lazy_source
from decoy_engine.release import __version__

ROWS = 20_000
NOTICE = "memory_may_not_fit"
GIB = 1 << 30


class Events:
    def __init__(self) -> None:
        self.seen: list[Any] = []

    def on_event(self, event: Any) -> None:
        self.seen.append(event)

    def notices(self) -> list[Any]:
        return [e for e in self.seen if getattr(e, "code", None) == NOTICE]


def _ceiling(monkeypatch: pytest.MonkeyPatch, value: int) -> None:
    for module in (out_of_core, _budget):
        monkeypatch.setattr(module, "detect_effective_memory_bytes", lambda: value)


def _job(tmp_path: Path, *, shuffle: bool = True) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    table = pa.table({"a": [f"value-{i:08d}" for i in range(ROWS)], "b": list(range(ROWS))})
    pq.write_table(table, tmp_path / "t.parquet")
    column = (
        {"name": "a", "strategy": "shuffle"}
        if shuffle
        else {
            "name": "a",
            "strategy": "redact",
        }
    )
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "tables": [{"name": "t", "columns": [column, {"name": "b", "strategy": "passthrough"}]}],
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
    }
    return PipelineConfig.model_validate(config).model_dump(), {"t": table}


def _run(config: dict[str, Any], sources: Any, **kwargs: Any) -> tuple[Any, Events]:
    events = Events()
    result = run_pipeline(config, sources, engine_version=__version__, progress=events, **kwargs)
    return result, events


def test_a_held_job_that_may_not_fit_gets_one_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _job(tmp_path)
    _ceiling(monkeypatch, 16 * 1024 * 1024)
    result, events = _run(config, sources)
    (notice,) = events.notices()
    counts = dict(notice.reason.context.counts)
    assert counts["limit_bytes"] == 16 * 1024 * 1024
    assert counts["need_bytes"] * 0.6 > counts["limit_bytes"]
    stored = result.quality_metrics["memory_notice"]
    assert stored == {
        "need_bytes": counts["need_bytes"],
        "limit_bytes": counts["limit_bytes"],
        "limit_is_container": counts["limit_is_container"],
    }


def test_no_notice_where_the_job_fits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, sources = _job(tmp_path)
    _ceiling(monkeypatch, 64 * GIB)
    result, events = _run(config, sources)
    assert events.notices() == []
    assert "memory_notice" not in result.quality_metrics


def test_explain_carries_the_assessment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, sources = _job(tmp_path)
    _ceiling(monkeypatch, 16 * 1024 * 1024)
    plan = explain_pipeline(config, sources, engine_version=__version__)
    assert plan.memory is not None
    assert plan.memory["need_bytes"] * 0.6 > plan.memory["limit_bytes"]


@pytest.mark.parametrize("entry", ["run", "explain"])
def test_the_notice_comes_before_the_first_whole_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    # A declared type keeps the table from streaming its input, so the fallback reads it whole.
    config, _ = _job(tmp_path, shuffle=False)
    config["tables"][0]["columns"][0].update(
        logical_type="string", parse_format={"id": "string/exact/v1"}
    )
    _ceiling(monkeypatch, 16 * 1024 * 1024)
    lazy = {"t": build_lazy_source("t", config["sources"]["t"])}
    order: list[str] = []
    real = _lazy_input.materialize_source
    monkeypatch.setattr(
        _lazy_input, "materialize_source", lambda v: order.append("read") or real(v)
    )

    class Order(Events):
        def on_event(self, event: Any) -> None:
            if getattr(event, "code", None) == NOTICE:
                order.append("notice")

    call = run_pipeline if entry == "run" else explain_pipeline
    call(
        config,
        lazy,
        engine_version=__version__,
        progress=Order(),
        tuning=_resident_fallback(),
    )
    assert order[:2] == ["notice", "read"]
    assert order.count("notice") == 1


def _resident_fallback() -> Any:
    from decoy_engine.execution import RunTuning

    return RunTuning(resident_fallback=True)


def _linked(tmp_path: Path, *, cycle: bool, rows: int = ROWS) -> tuple[dict[str, Any], Any]:
    parent = pa.table(
        {"pid": [f"P{i:08d}" for i in range(rows)], "manager": [f"C{i:08d}" for i in range(rows)]}
    )
    child = pa.table(
        {"id": [f"C{i:08d}" for i in range(rows)], "pid": [f"P{i:08d}" for i in range(rows)]}
    )
    for name, table in (("p", parent), ("c", child)):
        pq.write_table(table, tmp_path / f"{name}.parquet")

    def col(name: str, namespace: str | None) -> dict[str, Any]:
        if namespace is None:
            return {"name": name, "strategy": "passthrough"}
        return {"name": name, "strategy": "hash", "namespace": namespace}

    relationships = [
        {
            "parent": {"table": "p", "columns": ["pid"]},
            "children": [{"table": "c", "columns": ["pid"]}],
            "orphan_policy": "preserve",
            "namespace": "pid",
        }
    ]
    if cycle:
        relationships.append(
            {
                "parent": {"table": "c", "columns": ["id"]},
                "children": [{"table": "p", "columns": ["manager"]}],
                "orphan_policy": "preserve",
                "namespace": "cid",
            }
        )
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": "env:NOTICE_SECRET"},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in ("p", "c")
        },
        "tables": [
            {"name": "p", "columns": [col("pid", "pid"), col("manager", "cid" if cycle else None)]},
            {"name": "c", "columns": [col("id", "cid" if cycle else None), col("pid", "pid")]},
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"o{n}.parquet")}
            for n in ("p", "c")
        },
        "relationships": relationships,
    }
    return PipelineConfig.model_validate(config).model_dump(), {"p": parent, "c": child}


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTICE_SECRET", "5a" * 32)


def test_a_sequential_job_gets_the_one_notice_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 24 * 1024 * 1024)
    result, events = _run(
        config,
        sources,
        execution_mode="auto",
        out_of_core_threshold_rows=10**9,
        tuning=_no_byte_routing(),
    )
    assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
    assert len(events.notices()) == 1
    assert [
        e
        for e in events.seen
        if getattr(e, "code", None) == str(reasons.route.FK_SEQUENTIAL_FIT_UNVERIFIED)
    ] == []


def _no_byte_routing() -> Any:
    from decoy_engine.execution import RunTuning

    return RunTuning(byte_estimate_routing=False)
