"""One notice before a job that holds its data and may not fit, and what carries it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import ExecutionError, explain_pipeline, out_of_core, run_pipeline
from decoy_engine.execution._mem_estimate import FullFrameFit
from decoy_engine.execution.out_of_core import _budget
from decoy_engine.execution.pipeline import _lazy_input, _memory_notice
from decoy_engine.execution.pipeline._memory_notice import NOTICE_FACTOR
from decoy_engine.profile import build_lazy_source
from decoy_engine.release import __version__
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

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


def _small_machine(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """A machine whose limit is under this test's input. The routing budget has a 64 MiB floor,
    which a real machine's limit is far above; lowering it keeps the budget inside the limit."""
    _ceiling(monkeypatch, limit)
    monkeypatch.setattr(_budget, "_MIN_BUDGET_BYTES", 1)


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
    assert counts["need_bytes"] * NOTICE_FACTOR > counts["limit_bytes"]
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
    assert plan.memory["need_bytes"] * NOTICE_FACTOR > plan.memory["limit_bytes"]


@pytest.mark.parametrize("entry", ["run", "explain"])
def test_the_notice_comes_before_the_first_whole_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    # A token vault keeps no table lazy, so the fallback reads it whole.
    from decoy_engine.vault import vault_writer_for_config

    config, _ = _job(tmp_path, shuffle=False)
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
        vault_writer=vault_writer_for_config(config, key_provider=THROWAWAY_KEY_PROVIDER),
        key_provider=THROWAWAY_KEY_PROVIDER,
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


# -- an admission that used to be a refusal -----------------------------------------------------

_BUDGET = 64 * 1024 * 1024  # the routing budget no estimate fits
_REFUSED = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED


def _no_probe() -> Any:
    from decoy_engine.execution import RunTuning

    return RunTuning(probe_routing=False)


def _relaxed(config: dict[str, Any], sources: Any, **kwargs: Any) -> tuple[Any, Events]:
    return _run(config, sources, out_of_core_budget_bytes=_BUDGET, tuning=_no_probe(), **kwargs)


def test_a_linked_key_cycle_that_cannot_be_priced_to_fit_runs_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, sources = _linked(tmp_path, cycle=True)
    _ceiling(monkeypatch, 64 * GIB)  # far above the price: the notice is owed anyway
    result, events = _relaxed(config, sources)
    assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
    assert len(events.notices()) == 1
    assert result.quality_metrics["memory_notice"]["limit_bytes"] == 64 * GIB
    assert result.outputs["c"].num_rows == ROWS


def test_a_floor_above_the_limit_refuses_the_cycle_before_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _ = _linked(tmp_path, cycle=True)
    _small_machine(monkeypatch, 200_000)
    sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
    reads: list[str] = []
    real = _lazy_input.materialize_source
    monkeypatch.setattr(
        _lazy_input, "materialize_source", lambda v: reads.append("read") or real(v)
    )
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(
            config,
            sources,
            engine_version=__version__,
            progress=Events(),
            out_of_core_budget_bytes=150_000,
            tuning=_fallback_without_probe(),
        )
    assert refused.value.code == reasons.runtime.FK_INPUT_EXCEEDS_MEMORY
    assert reads == []


def test_a_cycle_the_caller_already_holds_runs_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A caller table's buffers are not proven bytes, so they refuse nothing.
    config, sources = _linked(tmp_path, cycle=True)
    _ceiling(monkeypatch, 100_000)
    result, events = _relaxed(config, sources)
    assert result.outputs["c"].num_rows == ROWS
    assert len(events.notices()) == 1


def _fallback_without_probe() -> Any:
    from decoy_engine.execution import RunTuning

    return RunTuning(resident_fallback=True, probe_routing=False)


def test_a_vault_job_of_a_cycle_runs_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.vault import vault_writer_for_config

    config, sources = _linked(tmp_path, cycle=True)
    config["tables"][0]["columns"][0]["vault"] = True
    _ceiling(monkeypatch, 64 * GIB)
    result, events = _relaxed(config, sources, vault_writer=vault_writer_for_config(config))
    assert result.outputs["c"].num_rows == ROWS
    assert len(events.notices()) == 1


def test_the_plan_says_the_cycle_runs(tmp_path: Path) -> None:
    config, sources = _linked(tmp_path, cycle=True)
    planned = explain_pipeline(
        config,
        sources,
        engine_version=__version__,
        out_of_core_budget_bytes=_BUDGET,
        tuning=_no_probe(),
    )
    assert planned.route == "full_frame"


@pytest.mark.parametrize(("peak", "admitted"), [(GIB, True), (100 * GIB, False)])
def test_a_measured_peak_far_over_the_limit_still_refuses(peak: int, admitted: bool) -> None:
    fit = FullFrameFit(False, GIB, 2 * GIB, GIB, 8 * GIB, probe_peak_bytes=peak)
    with _memory_notice.notice_scope():
        answer = _memory_notice.admits_with_notice(
            False, fit, reasons.route.CROSS_TABLE_CYCLE, vault_writer=None
        )
    assert answer is admitted


# -- a linked job whose output is checked -------------------------------------------------------

_CHECKS = [{"fidelity_report": True}, {"post_validation": True}]
_CHECK_IDS = ["fidelity", "output_check"]


@pytest.mark.parametrize("check", _CHECKS, ids=_CHECK_IDS)
@pytest.mark.parametrize("lazy", [False, True], ids=["resident", "lazy"])
def test_a_checked_linked_job_runs_with_the_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: dict[str, bool], lazy: bool
) -> None:
    config, sources = _linked(tmp_path, cycle=False)
    _ceiling(monkeypatch, 64 * GIB)
    tuning = _no_probe()
    if lazy:
        sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
        tuning = _fallback_without_probe()
    result, events = _run(config, sources, out_of_core_budget_bytes=_BUDGET, tuning=tuning, **check)
    assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
    assert result.outputs["c"].num_rows == ROWS
    assert len(events.notices()) == 1


@pytest.mark.parametrize("check", _CHECKS, ids=_CHECK_IDS)
def test_a_checked_linked_job_over_the_limit_refuses_before_the_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: dict[str, bool]
) -> None:
    config, _ = _linked(tmp_path, cycle=False)
    _small_machine(monkeypatch, 200_000)
    sources = {n: build_lazy_source(n, config["sources"][n]) for n in ("p", "c")}
    reads: list[str] = []
    real = _lazy_input.materialize_source
    monkeypatch.setattr(
        _lazy_input, "materialize_source", lambda v: reads.append("read") or real(v)
    )
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(
            config,
            sources,
            engine_version=__version__,
            out_of_core_budget_bytes=150_000,
            tuning=_fallback_without_probe(),
            **check,
        )
    assert refused.value.code == reasons.runtime.FK_INPUT_EXCEEDS_MEMORY
    assert reads == []
