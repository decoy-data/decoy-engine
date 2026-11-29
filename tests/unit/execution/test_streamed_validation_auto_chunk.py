"""EXPECT-OFF-ROUTE S3: validators run on the auto-chunk route that streams to a sink.

A `validators:` block no longer keeps a streaming run resident. The write proxy hands each published
batch to the run's validation session, the session finishes before the commit, and a failing check
aborts the stage. A paired check reads the matching source rows from a resident table or, for a lazy
source, from a second batched read of the scoped columns. The reference sink and a wrapped sink stay
readable for the post-scan gate.

Mutations these tests kill (plan section 10): M3, M4, M5, M8, M14.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.errors import ValidatorFailedError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution.test_b6a_publish import _job

pytestmark = pytest.mark.filterwarnings("ignore")

PASSING = [{"name": "regex_match", "columns": {"t": ["h"]}, "params": {"pattern": ".+"}}]
FAILING = [{"name": "regex_match", "columns": {"t": ["h"]}, "params": {"pattern": "^$"}}]
ROUTES = [pytest.param("native", marks=support.NEEDS_COMPANION), "oracle"]


def _run(cfg: dict[str, Any], src: Any, sink: Any, **extra: Any) -> Any:
    return run_pipeline(cfg, sources={support.TABLE: src}, sink=sink, **support.run_kwargs(**extra))


def _output(result: Any) -> tuple[str, str | None]:
    block = result.quality_metrics["auto_chunk"]["output"]
    return block["mode"], block["reason"]


def _statuses(result: Any) -> list[str]:
    return [r["status"] for r in result.quality_metrics["validation"]["validators"]["results"]]


def test_a_validator_job_streams_when_the_same_job_without_them_streams(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    bare_cfg, src = _job(tmp_path / "a")
    with_cfg, _ = _job(tmp_path / "b", validators=PASSING)
    bare = _run(bare_cfg, src, ParquetTransactionalSink(tmp_path / "out_a"))
    result = _run(with_cfg, src, ParquetTransactionalSink(tmp_path / "out_b"))
    assert _output(bare)[0] == "streamed", "the control job must stream"
    assert _output(result) == _output(bare)
    assert (
        result.quality_metrics["execution"]["route_reason"]
        == (bare.quality_metrics["execution"]["route_reason"])
    )


def test_every_configured_check_reports_its_result_on_the_streamed_route(tmp_path: Path) -> None:
    cfg, src = _job(tmp_path, validators=PASSING)
    result = _run(cfg, src, ParquetTransactionalSink(tmp_path / "out"))
    assert _output(result)[0] == "streamed"
    assert _statuses(result) == ["passed"]


def test_a_failing_check_commits_nothing_and_leaves_no_staging(tmp_path: Path) -> None:
    cfg, src = _job(tmp_path, validators=FAILING)
    sink = b6a.RecordingSink(ParquetTransactionalSink(tmp_path / "out"))
    with pytest.raises(ValidatorFailedError):
        _run(cfg, src, sink)
    assert sink.count("commit") == 0
    assert sink.count("abort") == 1
    assert not (tmp_path / "out").exists()


def test_the_validator_failure_is_not_recorded_as_a_failed_commit(tmp_path: Path) -> None:
    cfg, src = _job(tmp_path, validators=FAILING)
    sink = ParquetTransactionalSink(tmp_path / "out")
    with pytest.raises(ValidatorFailedError) as raised:
        _run(cfg, src, sink)
    assert sink.publication_evidence.last_operation is not reasons.Operation.COMMIT
    assert raised.value.__cause__ is None


def test_a_passing_run_writes_each_batch_once_and_commits_once(tmp_path: Path) -> None:
    cfg, src = _job(tmp_path, validators=PASSING)
    sink = b6a.RecordingSink(ParquetTransactionalSink(tmp_path / "out"))
    _run(cfg, src, sink)
    assert sink.count("write_batches") == 1
    assert sink.count("commit") == 1
    assert sink.table("t").num_rows == support.ROWS


# --- V5: a paired check against the streamed output ----------------------------------------------


def _paired_cfg(tmp_path: Path, strategy: str) -> tuple[dict[str, Any], pa.Table]:
    cfg, src = _job(tmp_path, validators=[{"name": "leak_check", "params": {"min_rows": 5}}])
    keep = support.truncate_col("h", length=100) if strategy == "keep" else support.hash_col("h")
    cfg["tables"][0]["columns"] = [keep, support.redact_col("r")]
    return cfg, src


def _verdict(cfg: dict[str, Any], sources: dict[str, Any], sink: Any, **extra: Any) -> Any:
    try:
        result = run_pipeline(cfg, sources=sources, sink=sink, **support.run_kwargs(**extra))
    except ValidatorFailedError as exc:
        return "failed", dataclasses.replace(exc.report, elapsed_ms=0.0)
    return "ok", result


@pytest.mark.parametrize("lazy", [False, True], ids=["resident", "lazy"])
def test_leak_check_fails_a_no_op_column_on_the_streamed_route(tmp_path: Path, lazy: bool) -> None:
    cfg, src = _paired_cfg(tmp_path, "keep")
    source: Any = LazySource(Path(cfg["sources"]["t"]["path"])) if lazy else src
    streamed = _verdict(cfg, {"t": source}, ParquetTransactionalSink(tmp_path / "out"))
    resident = _verdict(cfg, {"t": src}, None)
    assert streamed[0] == "failed"
    assert streamed == resident, "the streamed report must equal the resident report"


@pytest.mark.parametrize("lazy", [False, True], ids=["resident", "lazy"])
def test_leak_check_passes_a_masked_column_on_the_streamed_route(
    tmp_path: Path, lazy: bool
) -> None:
    cfg, src = _paired_cfg(tmp_path, "masked")
    source: Any = LazySource(Path(cfg["sources"]["t"]["path"])) if lazy else src
    outcome, result = _verdict(cfg, {"t": source}, ParquetTransactionalSink(tmp_path / "out"))
    assert outcome == "ok"
    assert _statuses(result) == ["passed"]


def test_the_lazy_source_is_read_in_batches_never_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, _src = _paired_cfg(tmp_path, "keep")
    lazy = LazySource(Path(cfg["sources"]["t"]["path"]))
    whole: list[str] = []
    real = LazySource.to_table

    def spy(self: LazySource, *a: Any, **k: Any) -> Any:
        whole.append("to_table")
        return real(self, *a, **k)

    monkeypatch.setattr(LazySource, "to_table", spy)
    with pytest.raises(ValidatorFailedError):
        run_pipeline(
            cfg,
            sources={"t": lazy},
            sink=ParquetTransactionalSink(tmp_path / "out"),
            **support.run_kwargs(),
        )
    assert whole == [], "the paired read must be batched, not a whole-table read"


# --- the post-scan gate still reads the wrapped sink ---------------------------------------------


def test_the_gate_still_reads_the_reference_sink_through_the_observer(tmp_path: Path) -> None:
    cfg, src = _job(tmp_path, validators=PASSING, post_scan={"integrity": True})
    result = _run(cfg, src, ParquetTransactionalSink(tmp_path / "out"))
    assert _output(result)[0] == "streamed"
    report = result.quality_metrics["post_scan_integrity"]
    assert report["verdict"]["blocking"] is False, "the integrity gate must have judged the output"
    assert _statuses(result) == ["passed"]


# --- the multi-table split streams every dispatched table ---------------------------------------


def _split_job(tmp_path: Path, pattern: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    from tests.unit.execution import _multi_table_support as mt

    tables = {
        "a": (mt.std_columns("na"), mt.string_table(tag="a")),
        "b": (mt.std_columns("nb"), mt.string_table(tag="b")),
    }
    validators = [
        {"name": "regex_match", "columns": {"a": ["h"], "b": ["h"]}, "params": {"pattern": pattern}}
    ]
    return mt.build_job(tmp_path, tables, extra={"validators": validators})


def _split_kwargs() -> dict[str, Any]:
    from tests.unit.execution import _multi_table_support as mt

    return mt.kw()


def test_a_multi_table_split_judges_every_table_it_streams(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.execution import _multi_table_support as mt

    cfg, sources = _split_job(tmp_path, ".+")
    calls = mt.spy_split(monkeypatch)
    sink = ParquetTransactionalSink(tmp_path / "out")
    result = run_pipeline(cfg, sources=sources, sink=sink, **_split_kwargs())
    assert len(calls) == 1, "the control job must take the split"
    assert _statuses(result) == ["passed"]
    assert sorted(p.stem for p in (tmp_path / "out").glob("*.parquet")) == ["a", "b"]


def test_a_failing_check_on_one_split_table_commits_neither(tmp_path: Path) -> None:
    cfg, sources = _split_job(tmp_path, "^$")
    sink = b6a.RecordingSink(ParquetTransactionalSink(tmp_path / "out"))
    with pytest.raises(ValidatorFailedError):
        run_pipeline(cfg, sources=sources, sink=sink, **_split_kwargs())
    assert sink.count("commit") == 0
    assert not (tmp_path / "out").exists()
