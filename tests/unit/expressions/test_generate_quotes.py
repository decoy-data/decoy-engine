"""A generate column's expression reads single-quoted text, as `when:` does."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine import run_pipeline
from decoy_engine.config import PipelineConfig


@pytest.mark.parametrize("quote", ["'", '"'])
def test_a_generate_column_joins_quoted_text(tmp_path: Path, quote: str) -> None:
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {},
            "tables": [
                {
                    "name": "t",
                    "row_count": 2,
                    "generate_columns": [
                        {"name": "tier", "type": "categorical", "categories": ["Gold"]},
                        {"name": "id", "type": "sequence", "start": 1},
                        {
                            "name": "label",
                            "type": "derived",
                            "expression": f"concat(tier, {quote}-{quote}, id)",
                        },
                    ],
                }
            ],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "t.csv")}},
        }
    ).model_dump()
    result = run_pipeline(config, {}, engine_version="test")
    assert result.outputs["t"].column("label").to_pylist() == ["Gold-1", "Gold-2"]
