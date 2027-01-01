"""Identity compares each output row with the source row it came from, after every removal, and
a typed column also with the text it was written as. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution.pipeline.post_scan import _gate
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError, run_post_mask
from tests.acceptance._f06_support import PROTECTED_QUARANTINE
from tests.acceptance.test_f06_route_parity import _runtime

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
        {"name": "q", "strategy": "passthrough", **declared},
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
    assert out.column("q").to_pylist() == stayed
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
    assert failed == ["s"]


@pytest.mark.parametrize("way", WAYS)
def test_the_checks_get_the_source_text_of_the_surviving_rows(
    way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, pa.Table]] = []
    real = _gate.run_post_mask

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["_texts"])
        return real(*args, **kwargs)

    monkeypatch.setattr(_gate, "run_post_mask", spy)

    _run(tmp_path, way)

    (texts,) = seen
    assert texts["t"].column_names == ["q"]
    # The parse and render removals are gone; the row error is applied by the check itself.
    assert texts["t"].column("q").to_pylist() == [
        f"{i:04d}" for i in range(ROWS) if i not in (PARSE_BAD, FORMAT_BAD)
    ]


def test_text_output_that_is_the_source_text_counts_as_unchanged() -> None:
    source = {"t": pd.DataFrame({"n": pd.Series([7, 8, 9], dtype="int64")})}
    output = {"t": pd.DataFrame({"n": pd.Series(["0007", "0008", "0009"], dtype=object)})}
    text = {"t": pa.table({"n": ["0007", "0008", "0009"]})}
    config = {"tables": [{"name": "t", "columns": [{"name": "n", "strategy": "hash"}]}]}

    report = run_post_mask(source, output, config=config, _texts=text)

    assert [f["severity"] for f in report["policy_validation"]] == ["fail"]
