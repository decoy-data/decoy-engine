"""A sequential run that hands its outputs back is compared with the caller's input as it stands:
the route transforms, limits and loads its tables itself. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine import RunTuning, reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline, stream_precheck
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError

ROWS = 12
INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
MDY: dict[str, Any] = {
    "logical_type": "date",
    "parse_format": {"id": "date/strptime/v1", "format": "%m/%d/%Y"},
    "output_format": {"id": "date/strftime/v1", "format": "%m/%d/%Y"},
}


def _linked(
    folder: Path, child: dict[str, list[str]], columns: list[dict[str, Any]], **table: Any
) -> dict[str, Any]:
    ids = [f"{100 + i}" for i in range(ROWS)]
    for name, texts in (("p", {"id": ids}), ("c", {"pid": ids, **child})):
        rows = [",".join(row) for row in zip(*texts.values(), strict=True)]
        (folder / f"{name}.csv").write_text("\n".join([",".join(texts), *rows]) + "\n")
    key = {"strategy": "hash", "namespace": "k", "error_policy": "fail", **INTEGER}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "sources": {
            n: {"type": "file", "format": "csv", "has_header": True, "path": f"{folder}/{n}.csv"}
            for n in ("p", "c")
        },
        "tables": [
            {"name": "p", "columns": [{"name": "id", **key}]},
            {"name": "c", "columns": [{"name": "pid", **key}, *columns], **table},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in ("p", "c")
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _lazy(config: dict[str, Any]) -> dict[str, Any]:
    return {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}


def _run(config: dict[str, Any], **knobs: Any) -> Any:
    return run_pipeline(
        config,
        _lazy(config),
        engine_version="cast-gate",
        execution_mode="sequential",
        auto_chunk=False,
        tuning=RunTuning(unified_slice=False),
        **knobs,
    )


@pytest.mark.parametrize("loader", [False, True], ids=["sources", "sources-and-loader"])
def test_a_row_the_limit_drops_is_not_read_again(loader: bool, tmp_path: Path) -> None:
    values = [f"{200 + i}" for i in range(ROWS - 1)] + ["x"]
    columns = [
        {"name": "n", "strategy": "hash", "namespace": "n", "error_policy": "fail", **INTEGER}
    ]
    limit = {"transforms": [{"op": "limit", "n": ROWS - 1}]}
    config = _linked(tmp_path, {"n": values}, columns, **limit)
    knobs: dict[str, Any] = {}
    if loader:
        clean = tmp_path / "clean"
        clean.mkdir()
        _linked(clean, {"n": [*values[:-1], "999"]}, columns, **limit)
        text = {"pid": pa.string(), "n": pa.string(), "id": pa.string()}
        tables = {
            n: pacsv.read_csv(
                clean / f"{n}.csv", convert_options=pacsv.ConvertOptions(column_types=text)
            )
            for n in ("p", "c")
        }
        knobs = {
            "source_loader": tables.__getitem__,
            "source_loader_schemas": {n: t.schema for n, t in tables.items()},
        }

    result = _run(config, **knobs)

    assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
    report = result.quality_metrics["post_scan_integrity"]
    print("REPORT", loader, {k: v for k, v in report.items() if k != "generated_at"})
    assert not report["verdict"]["blocking"]


def _unshifted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(DateShiftStrategyHandler, "run", lambda self, df, c, p, ctx: (df, []))


def _dated(tmp_path: Path) -> dict[str, Any]:
    values = [f"01/{1 + i:02d}/2020" for i in range(ROWS)]
    columns = [
        {
            "name": "d",
            "strategy": "date_shift",
            "namespace": "d",
            "provider_config": {"min_days": 1, "max_days": 9},
            "error_policy": "fail",
            **MDY,
        }
    ]
    return _linked(tmp_path, {"d": values}, columns)


def test_an_unchanged_date_in_its_own_output_format_still_blocks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _dated(tmp_path)
    _unshifted(monkeypatch)

    with pytest.raises(PostScanBlockedError) as blocked:
        _run(config)

    report = blocked.value.report
    print("REPORT date", {k: v for k, v in report.items() if k != "generated_at"})
    assert ("d", "fail") in [(f["column"], f["severity"]) for f in report["policy_validation"]]


def _single(tmp_path: Path) -> dict[str, Any]:
    values = [f"01/{1 + i:02d}/2020" for i in range(ROWS)]
    (tmp_path / "t.csv").write_text("\n".join(["d", *values]) + "\n")
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "post_scan": {"integrity": True},
        "sources": {
            "t": {"type": "file", "format": "csv", "has_header": True, "path": f"{tmp_path}/t.csv"}
        },
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "d",
                        "strategy": "date_shift",
                        "namespace": "d",
                        "provider_config": {"min_days": 1, "max_days": 9},
                        "error_policy": "fail",
                        **MDY,
                    }
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    return PipelineConfig.model_validate(raw).model_dump()


def test_a_column_with_an_output_format_is_not_streamed_into_a_sink(tmp_path: Path) -> None:
    """It can still run in chunks whose output is collected."""
    config = _single(tmp_path)

    assert stream_precheck(config) is not None
    with pytest.raises(ExecutionError) as refused:
        run_pipeline(
            config,
            _lazy(config),
            engine_version="cast-gate",
            sink=ParquetTransactionalSink(tmp_path / "out"),
            execution_mode="stream",
        )
    assert refused.value.code == reasons.runtime.STREAMING_UNAVAILABLE
