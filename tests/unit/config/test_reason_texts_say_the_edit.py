"""The pre-run refusals say what to change; a caller that shows only the code's text gets that."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons, run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.errors import PipelineValidationError


@pytest.mark.parametrize(
    ("code", "edits"),
    [
        ("source_file.has_header_required", ["has_header: true", "has_header: false"]),
        ("source_file.declared_column_missing", ["Remove it", "fix its name or type"]),
        ("post_scan_inactive", ["post_scan.integrity: true", "ner in post_scan.detectors"]),
    ],
)
def test_the_reason_text_names_the_edit(code: str, edits: list[str]) -> None:
    summary = str(reasons.safe_reason_summary("config", code))
    assert all(edit in summary for edit in edits)


def test_a_declared_column_that_the_source_lacks_is_in_the_error_path(tmp_path: Path) -> None:
    source = tmp_path / "a.csv"
    source.write_text("a\n1\n")
    columns: list[dict[str, Any]] = [{"name": n, "strategy": "redact"} for n in ("a", "c")]
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {
                "t": {"type": "file", "format": "csv", "has_header": True, "path": str(source)}
            },
            "tables": [{"name": "t", "columns": columns}],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
        }
    ).model_dump()
    with pytest.raises(PipelineValidationError) as refused:
        run_pipeline(config, {"t": pa.table({"a": ["1"]})}, engine_version="test")
    assert refused.value.code == "source_file.declared_column_missing"
    assert refused.value.path == "tables[0].columns[1]"
