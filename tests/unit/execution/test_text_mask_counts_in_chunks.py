"""A `text_mask` count is the same whether the rows are masked in one chunk or in several."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig

_SECRET = "TEXT_MASK_COUNT_SECRET"


def _warnings(chunk_rows: int) -> list[dict[str, Any]]:
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{_SECRET}"},
        "sources": {"t": {"type": "file", "format": "parquet", "path": "t.parquet"}},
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
    # Two rows, each with the same short spans: equal warnings when each row is its own chunk.
    source = pa.table({"s": ["home zip 12345 on file"] * 2})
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
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(_SECRET, "5a" * 32)
    whole = _warnings(2)
    assert [d["total"] for d in whole] == [2]
    assert _warnings(1) == whole
