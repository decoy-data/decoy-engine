"""A linked job over its routing budget, writing to a sink that asks for its written keys to be
checked. The route that streams in chunks holds nothing and sends no memory notice; the route that
holds one table at a time sends it. Both are checked and published. `explain_pipeline` says what the
run will do, and a text column with empty cells does not silence the notice. All values are made
up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import explain_pipeline
from tests.unit.execution import test_memory_notice as notice
from tests.unit.execution.post_scan import test_written_keys as written

BUDGET = 64 << 20


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(written.SECRET_VAR, "5a" * 32)


def _no_nulls(monkeypatch: pytest.MonkeyPatch) -> None:
    """The price needs a width for every text column; the shared shape leaves one with nulls."""
    real = written._tables

    def filled() -> dict[str, pa.Table]:
        tables = real()
        rows = tables["notes"].num_rows
        tables["notes"] = tables["notes"].set_column(
            2, "text", pa.array([f"t{i}" for i in range(rows)])
        )
        return tables

    monkeypatch.setattr(written, "_tables", filled)


@pytest.mark.parametrize(
    ("shape", "route", "notices"),
    [("hash-keys", "out_of_core", 0), ("fpe-keys", "sequential", 1)],
)
def test_a_linked_job_over_budget_is_checked_and_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: str, route: str, notices: int
) -> None:
    _no_nulls(monkeypatch)
    config = written._config(tmp_path, shape)
    notice._small_machine(monkeypatch, 66 << 20)
    events, sink = notice.Events(), written.WrittenSink()

    result = written._run(
        config,
        sink=sink,
        progress=events,
        out_of_core_budget_bytes=BUDGET,
        tuning=notice._fallback_without_probe(),
    )

    assert result.quality_metrics["execution"]["execution_mode"] == route
    assert len(events.notices()) == notices
    assert ("memory_notice" in result.quality_metrics) is bool(notices)
    assert sink.committed and sorted(sink.tables) == ["notes", "patients", "visits"]
    assert result.outputs == {}
    assert result.quality_metrics["post_scan_integrity"]["keys"]


def test_explain_and_run_agree_that_a_chunked_linked_job_gets_no_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`explain_pipeline` is told the sink, so it names the route the run takes."""
    _no_nulls(monkeypatch)
    config = written._config(tmp_path, "hash-keys")
    notice._small_machine(monkeypatch, 66 << 20)
    shared: dict[str, Any] = {
        "out_of_core_budget_bytes": BUDGET,
        "tuning": notice._fallback_without_probe(),
    }
    events = notice.Events()
    result = written._run(config, sink=written.WrittenSink(), progress=events, **shared)
    assert result.quality_metrics["execution"]["execution_mode"] == "out_of_core"
    assert events.notices() == []

    plan = explain_pipeline(
        config,
        written._lazy(config),
        engine_version="written-keys",
        sink=written.WrittenSink(),
        **shared,
    )

    assert plan.route == "out_of_core"
    assert not plan.memory_notice_due


def test_a_linked_job_with_empty_text_cells_far_over_the_limit_gets_the_notice_on_sequential(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`notes.text` of the shared shape has empty cells."""
    config = written._config(tmp_path, "fpe-keys")
    notice._small_machine(monkeypatch, 66 << 20)
    events, sink = notice.Events(), written.WrittenSink()

    result = written._run(
        config,
        sink=sink,
        progress=events,
        out_of_core_budget_bytes=BUDGET,
        tuning=notice._fallback_without_probe(),
    )

    assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
    assert sink.committed
    assert len(events.notices()) == 1


def test_a_table_with_empty_text_cells_far_over_the_limit_gets_the_notice_on_full_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _ = notice._job(tmp_path)
    table = pa.table(
        {
            "a": [None if i % 5 == 0 else f"value-{i:08d}" for i in range(notice.ROWS)],
            "b": list(range(notice.ROWS)),
        }
    )
    pq.write_table(table, tmp_path / "t.parquet")
    notice._ceiling(monkeypatch, 1 << 20)

    result, events = notice._run(config, {"t": table})

    assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
    assert len(events.notices()) == 1
