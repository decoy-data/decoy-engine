"""Identity compares each output row with the source row it came from, after every removal, and
a typed column also with the text it was written as. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.declared_casting._texts import SourceTexts
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution.pipeline.post_scan import _gate, _judge
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import (
    KeptRows,
    PostScanBlockedError,
    TypedRun,
    run_post_mask,
)
from tests.acceptance._f06_support import PROTECTED_QUARANTINE
from tests.acceptance.test_f06_route_parity import _runtime
from tests.unit.execution._r3_scenarios import without_companion

ROWS = 30
WAYS = {
    "resident": {"auto_chunk": False, "tuning": RunTuning(unified_slice=False)},
    "collected-chunks": {"auto_chunk_threshold_rows": 5, "chunk_size_rows": 4},
}
PARSE_BAD, FORMAT_BAD, ROW_BAD = 3, 11, 19


def _removed(way: str) -> tuple[int, ...]:
    """The chunk lane refuses a row error, so its job loses two rows and the resident one three."""
    return (
        (PARSE_BAD, FORMAT_BAD) if way == "collected-chunks" else (PARSE_BAD, FORMAT_BAD, ROW_BAD)
    )


def _job(folder: Path, way: str) -> dict[str, Any]:
    """Each removal takes another row: a cast parse, a cast render and a row error."""
    q = [f"{i:04d}" for i in range(ROWS)]
    w = [str(i) for i in range(ROWS)]
    d = [f"2020-01-{1 + i % 28:02d}" for i in range(ROWS)]
    q[PARSE_BAD], w[FORMAT_BAD] = "x", "1234567"
    if ROW_BAD in _removed(way):
        d[ROW_BAD] = "not-a-date"
    texts = {"q": q, "w": w, "d": d, "s": [f"name{i}" for i in range(ROWS)]}
    rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
    (folder / "t.csv").write_text("\n".join([",".join(texts), *rows]) + "\n")
    declared = {
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
        "error_policy": "quarantine",
    }
    padded = {
        "id": "integer/zero-pad/v1",
        "width": 4,
        "width_unit": "code_points",
        "signed": True,
        "bit_width": 64,
    }
    columns = [
        {"name": "q", "strategy": "hash", "namespace": "q", **declared},
        {"name": "w", "strategy": "passthrough", **declared, "output_format": padded},
        {
            "name": "d",
            "strategy": "date_shift",
            "namespace": "d",
            "provider_config": {"min_days": 1, "max_days": 9, "date_format": "%Y-%m-%d"},
        },
        {"name": "s", "strategy": "hash", "namespace": "s"},
    ]
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "protected_quarantine": PROTECTED_QUARANTINE,
        "quarantine": {
            "enabled": True,
            "output_path": str(folder / "q.jsonl"),
            "triggers": ["format_error"],
        },
        "sources": {
            "t": {"type": "file", "format": "csv", "has_header": True, "path": f"{folder}/t.csv"}
        },
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _run(folder: Path, way: str) -> Any:
    config = _job(folder, way)
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    with without_companion():  # the unchanged mask is a stubbed Python handler
        return run_pipeline(
            config,
            sources,
            engine_version="identity-rows",
            quarantine_runtime=_runtime(folder / "protected"),
            **WAYS[way],
        )


def _unhashed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(HashStrategyHandler, "run", lambda self, df, c, p, ctx: (df, []))


@pytest.mark.parametrize("way", WAYS)
def test_a_good_job_publishes_exactly_the_rows_that_survive(way: str, tmp_path: Path) -> None:
    result = _run(tmp_path, way)

    out = result.outputs["t"]
    stayed = [i for i in range(ROWS) if i not in _removed(way)]
    assert out.num_rows == len(stayed)
    report = result.quality_metrics["post_scan_integrity"]
    assert not report["verdict"]["blocking"]
    severities = {f["column"]: f["severity"] for f in report["policy_validation"]}
    assert severities == {"q": "info", "w": "info", "d": "info", "s": "info"}


@pytest.mark.parametrize("way", WAYS)
def test_a_mask_that_does_not_fire_is_found_after_three_removals(
    way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unhashed(monkeypatch)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(tmp_path, way)

    failed = [
        f["column"] for f in blocked.value.report["policy_validation"] if f["severity"] == "fail"
    ]
    assert failed == ["q", "s"]


@pytest.mark.parametrize("way", WAYS)
def test_the_checks_get_the_source_text_of_the_surviving_rows(
    way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, pa.Table]] = []
    real = _gate.run_post_mask
    real_judged = _judge.judge_frames

    def spy(*args: Any, **kwargs: Any) -> Any:
        if "_typed" in kwargs:
            seen.append(kwargs["_typed"].texts)
        return real(*args, **kwargs)

    def spy_judged(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["typed"].texts)  # a table judged as it was masked
        return real_judged(*args, **kwargs)

    monkeypatch.setattr(_gate, "run_post_mask", spy)
    monkeypatch.setattr(_judge, "judge_frames", spy_judged)

    _run(tmp_path, way)

    (texts,) = seen
    assert texts["t"].column_names == ["q"]
    # The parse and render removals are gone; the row error is applied by the check itself.
    assert texts["t"].column("q").to_pylist() == [
        f"{i:04d}" for i in range(ROWS) if i not in (PARSE_BAD, FORMAT_BAD)
    ]


def _report(
    typed: list[Any],
    text: list[str],
    out: list[str],
    *,
    removed: tuple[int, ...] = (),
    when: str | None = None,
) -> dict[str, Any]:
    """The report over one typed integer column and its hashed output."""
    source = {"t": pd.DataFrame({"n": pd.Series(typed, dtype="int64")})}
    output = {"t": pd.DataFrame({"n": pd.Series(out, dtype=object)})}
    column = {"name": "n", "strategy": "hash", **({"when": when} if when else {})}
    return run_post_mask(
        source,
        output,
        config={"tables": [{"name": "t", "columns": [column]}]},
        _typed=TypedRun(
            texts={"t": pa.table({"n": pa.array(text, pa.string())})},
            spelled={"t": ["n"]},
            removed={"t": set(removed)} if removed else {},
        ),
    )


def _severities(report: dict[str, Any]) -> list[str]:
    return [f["severity"] for f in report["policy_validation"]]


def test_each_cell_is_unchanged_as_its_typed_value_or_its_text() -> None:
    report = _report([7, 8], ["0007", "0008"], ["7", "0008"])

    assert _severities(report) == ["fail"]


def test_the_rows_a_condition_selects_read_the_text_too() -> None:
    kept = {("t", "n"): KeptRows.of(np.array([False, False, True]), np.array([False, False, True]))}
    source = {"t": pd.DataFrame({"n": pd.Series([7, 8, 9], dtype="int64")})}
    output = {"t": pd.DataFrame({"n": pd.Series(["7", "0008", "9"], dtype=object)})}

    report = run_post_mask(
        source,
        output,
        config={"tables": [{"name": "t", "columns": [{"name": "n", "strategy": "hash"}]}]},
        _kept=kept,
        _typed=TypedRun(
            texts={"t": pa.table({"n": ["0007", "0008", "0009"]})}, spelled={"t": ["n"]}
        ),
    )

    assert _severities(report) == ["fail"]


@pytest.mark.parametrize("published", [2, 4])
def test_rows_the_removals_do_not_explain_block(published: int) -> None:
    text = ["0001", "0002", "0003", "0004"]

    report = _report([1, 2, 3, 4], text, ["x"] * published, removed=(1,))

    assert report["pass_failed_with"] == "post_scan_rows_do_not_line_up"


def test_removing_every_row_leaves_nothing_to_compare() -> None:
    report = _report([1, 2], ["0001", "0002"], [], removed=(0, 1))

    assert report.get("pass_failed_with") is None


def test_missing_source_text_is_never_clean() -> None:
    source = {"t": pd.DataFrame({"n": pd.Series([7], dtype="int64")})}
    output = {"t": pd.DataFrame({"n": pd.Series(["0007"], dtype=object)})}

    report = run_post_mask(
        source,
        output,
        config={"tables": [{"name": "t", "columns": [{"name": "n", "strategy": "hash"}]}]},
        _typed=TypedRun(spelled={"t": ["n"]}),
    )

    assert report["pass_failed_with"] == "post_scan_source_text_is_missing"


def test_the_text_holder_shows_no_values() -> None:
    texts = SourceTexts({"t": ["n"]}, chunks=True)
    texts.keep("t", pa.table({"n": ["0007"]}), 0, ())

    assert "0007" not in repr(texts)
