"""T12: the post-run checks read `ip_prefix` as a row-level substitution strategy."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.validation.post._sample_filter import FRESH_TEXT_STRATEGIES
from decoy_engine.validators import validate
from decoy_engine.verification.postmask.residual_pii import check_residual_pii
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.ip_prefix import _run as r

# Every address of one /24: each output is some other row's source.
DENSE = [f"10.0.0.{i}" for i in range(256)]
KEEP_24 = {"keep_bits_v4": 24, "keep_bits_v6": 64}
CONFIG = {"tables": [{"name": "t", "columns": [r.column(keeps=KEEP_24)]}]}


def _severities(output: list[Any]) -> list[str]:
    findings = check_residual_pii(
        {"t": pd.DataFrame({"ip": output})},
        CONFIG,
        source_frames={"t": pd.DataFrame({"ip": DENSE})},
    )
    return [f.severity for f in findings if f.column == "ip"]


def _leak_findings(output: list[Any]) -> list[Any]:
    cfg = {"validators": [{"name": "leak_check"}], **CONFIG, "relationships": []}
    result = validate({"t": pa.table({"ip": output})}, cfg, sources={"t": pa.table({"ip": DENSE})})
    return list(result.findings)


def test_a_dense_prefix_passes_the_column_checks() -> None:
    masked = r.run_column(DENSE, KEEP_24)[0]
    assert not set(_severities(masked)) - {"info"}
    assert not _leak_findings(masked)


def test_the_column_checks_fail_a_column_that_did_not_change() -> None:
    assert _severities(DENSE) == ["fail"]
    assert _leak_findings(DENSE)


def test_the_residual_pii_check_marks_a_column_with_a_tenth_unchanged() -> None:
    masked = r.run_column(DENSE, KEEP_24)[0]
    assert set(_severities(DENSE[:26] + masked[26:])) & {"warning", "fail"}


def _job(tmp_path: Path, relationship: bool) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    """A dense prefix beside a sibling column that quarantines one row on a format error."""
    dates = ["2001-02-03"] * 256
    dates[100] = "not-a-date"
    columns = [
        r.column(keeps=KEEP_24),
        {
            "name": "d",
            "strategy": "date_shift",
            "namespace": "d",
            "provider_config": {"max_days": 3, "date_format": "%Y-%m-%d"},
        },
    ]
    ids = [str(i) for i in range(256)]
    sources = {"t": pa.table({"ip": DENSE, "d": dates, "key": ids})}
    columns.append({"name": "key", "strategy": "hash", "namespace": "k"})
    tables = [{"name": "t", "columns": columns}]
    relationships = []
    if relationship:
        sources["child"] = pa.table({"owner": pa.array(ids[:10])})
        owner = {"name": "owner", "strategy": "hash", "namespace": "k"}
        tables.append({"name": "child", "columns": [owner]})
        relationships = [
            {
                "parent": {"table": "t", "columns": ["key"]},
                "children": [{"table": "child", "columns": ["owner"]}],
                "orphan_policy": "remap",
                "namespace": "k",
            }
        ]
    paths = {}
    for name, table in sources.items():
        paths[name] = str(tmp_path / f"{name}.parquet")
        pq.write_table(table, paths[name])
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "quarantine": {
            "enabled": True,
            "output_path": str(tmp_path / "q.jsonl"),
            "triggers": ["format_error"],
        },
        "sources": {n: {"type": "file", "format": "parquet", "path": p} for n, p in paths.items()},
        "targets": {
            n: {"type": "file", "format": "parquet", "path": p + ".out"} for n, p in paths.items()
        },
        "tables": tables,
        "relationships": relationships,
    }
    return PipelineConfig.model_validate(raw).model_dump(), sources


def _enforced(config: dict[str, Any], sources: dict[str, pa.Table], **options: Any) -> Any:
    return run_pipeline(
        config,
        sources=sources,
        engine_version="t",
        key_provider=THROWAWAY_KEY_PROVIDER,
        post_validation=True,
        post_validation_enforce=True,
        execution_mode="full_frame",
        auto_chunk=False,
        **options,
    )


@pytest.mark.parametrize("relationship", [False, True], ids=["single_table", "payload_of_a_job"])
def test_a_quarantined_sibling_row_leaves_the_scan_passing(
    relationship: bool, tmp_path: Path
) -> None:
    config, sources = _job(tmp_path, relationship)
    result = _enforced(config, sources)
    assert result.outputs["t"].num_rows == 255
    summary = result.quality_metrics["quality_summary"]
    assert "leakage" not in summary["failed_checks"]
    assert "t.ip" not in summary["sampled_values"]


def test_the_leakage_scan_fails_a_column_with_a_tenth_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = type(SCALAR_HANDLERS["ip_prefix"])
    real = handler.run

    def keeps_a_tenth(self: Any, df: Any, column: str, *args: Any) -> Any:
        source = df[column].copy()
        out, warnings = real(self, df, column, *args)
        out.iloc[:26, out.columns.get_loc(column)] = source.iloc[:26]
        return out, warnings

    monkeypatch.setattr(handler, "run", keeps_a_tenth)
    config, source = r.single_table(DENSE, tmp_path, [r.column(keeps=KEEP_24)])
    summary = _enforced(config, {"t": source}).quality_metrics["quality_summary"]
    assert "leakage" in summary["failed_checks"]
    assert "10.0.0." not in json.dumps(summary)


def test_the_strategy_is_not_on_the_fresh_text_list() -> None:
    assert "ip_prefix" not in FRESH_TEXT_STRATEGIES
