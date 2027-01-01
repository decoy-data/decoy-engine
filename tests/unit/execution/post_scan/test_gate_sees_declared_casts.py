"""With post-scan integrity on, a typed column's source is compared by its declared type on every
way through a route. A value a mask left unchanged is then found however the source spells it.
All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._bucketize import BucketizeStrategyHandler
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._strategies._hash import HashStrategyHandler
from decoy_engine.execution._strategies._top_code import TopCodeStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.pipeline.post_scan._gate import PostScanGate
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError

ROWS = 40
# `collected` is the chunked run a caller with no sink gets: the automatic chunked lane, its
# output gathered before it is handed back.
WAYS = ("chunked", "collected", "resident-file", "resident-table")
HANDLERS = (
    HashStrategyHandler,
    DateShiftStrategyHandler,
    TopCodeStrategyHandler,
    BucketizeStrategyHandler,
)
INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
MASKS: dict[str, dict[str, Any]] = {
    "n": {"strategy": "hash", "namespace": "n", **INTEGER},
    "d": {
        "strategy": "date_shift",
        "namespace": "d",
        "provider_config": {"min_days": 1, "max_days": 9},
        "logical_type": "date",
        "parse_format": {"id": "date/strptime/v1", "format": "%m/%d/%Y"},
    },
    "s": {"strategy": "hash", "namespace": "s"},
}


def _texts() -> dict[str, list[str]]:
    return {
        "n": [f"{i:06d}" for i in range(ROWS)],
        "d": [f"01/{1 + i % 28:02d}/2020" for i in range(ROWS)],
        "s": [f"name{i}" for i in range(ROWS)],
    }


def _config(
    folder: Path,
    texts: dict[str, list[str]],
    *,
    masks: dict[str, dict[str, Any]] = MASKS,
    policy: str = "fail",
    distribution: bool = False,
) -> dict[str, Any]:
    path = folder / "t.csv"
    rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
    path.write_text("\n".join([",".join(texts), *rows]) + "\n", encoding="utf-8")
    columns = [
        {"name": n, **mask, **({"error_policy": policy} if "logical_type" in mask else {})}
        for n, mask in masks.items()
    ]
    post: dict[str, Any] = {"integrity": True}
    if distribution:
        post["distribution"] = {"tolerance_pct": 5}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": post,
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": str(path)}},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _run(config: dict[str, Any], way: str, folder: Path, texts: dict[str, list[str]]) -> Any:
    folder.mkdir(exist_ok=True)
    if way == "resident-table":
        sources: Any = {"t": pa.table(texts)}
    else:
        sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    if way == "chunked":
        knobs: dict[str, Any] = {
            "sink": ParquetTransactionalSink(folder / "out"),
            "execution_mode": "stream",
            "chunk_size_rows": 7,
        }
    elif way == "collected":
        knobs = {"auto_chunk_threshold_rows": 10, "chunk_size_rows": 7}
    else:
        knobs = {
            "execution_mode": "full_frame",
            "auto_chunk": False,
            "tuning": RunTuning(unified_slice=False),
        }
    result = run_pipeline(config, sources, engine_version="cast-gate", **knobs)
    if way == "collected":
        assert result.quality_metrics["auto_chunk"]["output"]["mode"] == "resident"
        assert result.quality_metrics["auto_chunk"]["mode"] != "full_frame"
    return result


def _unchanged(monkeypatch: pytest.MonkeyPatch, column: str) -> None:
    """The mask of `column` does not fire: its handler hands the column back as it got it."""
    for handler in HANDLERS:

        def run(self: Any, df: Any, name: str, plan: Any, ctx: Any, real: Any = handler.run) -> Any:
            return (df, []) if name == column else real(self, df, name, plan, ctx)

        monkeypatch.setattr(handler, "run", run)


def _blocked_columns(
    config: dict[str, Any], way: str, folder: Path, texts: dict[str, list[str]]
) -> set[str]:
    with pytest.raises(PostScanBlockedError) as blocked:
        _run(config, way, folder, texts)
    assert not list((folder / "out").glob("*.parquet"))
    report = blocked.value.report
    return {f["column"] for f in report["policy_validation"] if f["severity"] == "fail"}


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("column", ["n", "d"])
def test_an_unchanged_typed_value_blocks_however_the_source_spells_it(
    column: str, way: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = _texts()
    config = _config(tmp_path, texts)
    _unchanged(monkeypatch, column)

    assert _blocked_columns(config, way, tmp_path / way, texts) == {column}


@pytest.mark.parametrize(
    "mask",
    [
        {"strategy": "top_code", "provider_config": {"cap": 1000, "over_label": "over"}},
        {"strategy": "bucketize", "provider_config": {"width": 10}},
    ],
    ids=["top_code", "bucketize"],
)
def test_the_other_integer_masks_are_checked_the_same_way(
    mask: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = _texts()
    masks = {**MASKS, "n": {**mask, **INTEGER}}
    config = _config(tmp_path, texts, masks=masks)
    _unchanged(monkeypatch, "n")
    outcomes = {}
    for way in WAYS:
        outcomes[way] = _blocked_columns(config, way, tmp_path / way, texts)

    assert outcomes == {way: {"n"} for way in WAYS}


@pytest.mark.parametrize("distribution", [False, True], ids=["plain", "distribution"])
@pytest.mark.parametrize("policy", ["fail", "null"])
def test_a_clean_job_has_one_report_on_every_way_through(
    policy: str, distribution: bool, tmp_path: Path
) -> None:
    texts = _texts()
    if policy == "null":
        texts["n"][3], texts["d"][5] = "x", "13/45/2020"
    config = _config(tmp_path, texts, policy=policy, distribution=distribution)
    reports = []
    for way in WAYS:
        result = _run(config, way, tmp_path / way, texts)
        report = dict(result.quality_metrics["post_scan_integrity"])
        report.pop("generated_at", None)
        reports.append(report)

    assert all(report == reports[0] for report in reports[1:])
    assert not reports[0]["verdict"]["blocking"]


def test_a_generate_and_mask_job_checks_its_masked_table_by_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job with a generated table beside the masked one takes another way to the same gate."""
    texts = _texts()
    config = _config(tmp_path, texts)
    config["tables"].append(
        {"name": "g", "row_count": 5, "generate_columns": [{"name": "k", "type": "sequence"}]}
    )
    config["targets"]["g"] = {"type": "file", "format": "parquet", "path": "/dev/null.g"}
    config = PipelineConfig.model_validate(config).model_dump()
    attached: list[Any] = []
    real = PostScanGate.attach_cast_run

    def spy(self: PostScanGate, cast_run: Any) -> None:
        attached.append(cast_run)
        real(self, cast_run)

    monkeypatch.setattr(PostScanGate, "attach_cast_run", spy)
    _unchanged(monkeypatch, "n")
    sources = {"t": build_lazy_source("t", profile_descriptors(config)["t"])}

    with pytest.raises(PostScanBlockedError) as blocked:
        run_pipeline(config, sources, engine_version="cast-gate")

    report = blocked.value.report
    assert {f["column"] for f in report["policy_validation"] if f["severity"] == "fail"} == {"n"}
    assert attached
