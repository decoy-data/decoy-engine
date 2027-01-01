"""A `text_mask` count is the same whether the rows are masked in one chunk or in several."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig

_SECRET = "TEXT_MASK_COUNT_SECRET"


def _warnings(folder: Path, chunk_rows: int) -> list[dict[str, Any]]:
    # Two rows, each with the same short spans: equal warnings when each row is its own chunk.
    source = pa.table({"s": ["home zip 12345 on file"] * 2})
    pq.write_table(source, folder / "t.parquet")
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{_SECRET}"},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(folder / "t.parquet")}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "s",
                        "strategy": "text_mask",
                        "namespace": "n",
                        "provider_config": {
                            "sub_floor_span": "redact",
                            "unmatched_span_policy": "passthrough",
                        },
                    }
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "out.parquet"}},
    }
    result = run_pipeline(
        PipelineConfig.model_validate(config).model_dump(),
        {"t": source},
        engine_version="chunk-counts",
        auto_chunk_threshold_rows=1,
        chunk_size_rows=chunk_rows,
    )
    assert result.quality_metrics["auto_chunk"]["chunk_count"] == 2 // chunk_rows
    return [dict(w.detail) for w in result.warnings if w.code == "text_mask_sub_floor_span_handled"]


def test_the_sub_floor_count_does_not_depend_on_the_chunk_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_SECRET, "5a" * 32)
    whole = _warnings(tmp_path, 2)
    assert [d["total"] for d in whole] == [2]
    # The counts are data; `by_detector` is the text made from them.
    assert [(d["counts"], d["by_detector"]) for d in whole] == [({"us_zip": 2}, "us_zip=2")]
    assert _warnings(tmp_path, 1) == whole
