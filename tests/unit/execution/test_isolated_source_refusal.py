"""What a `source_file.*` refusal keeps across the isolated child process.

The child is handed tables, never a source file, so a CSV fault is met and raised in the caller.
A refusal that does arise in the child comes back as its reason: the result has no exception and no
table field, and the text holds no name."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline_isolated
from tests._child_module import install_child_module

pytestmark = pytest.mark.skipif(not hasattr(__import__("os"), "fork"), reason="needs a child")

PASSWORD = "madeUpPw9q"
CHILD = """
from decoy_engine.execution import _pipeline
from decoy_engine.profile._csv_reader import source_refusal


def refused(*args, **kwargs):
    raise source_refusal(
        "source_file.empty", f"postgres://loader:{PASSWORD}@db.invalid/people", "is empty"
    )


_pipeline.run_pipeline = refused
"""


def test_a_refusal_in_the_child_keeps_its_reason_and_no_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_child_module(monkeypatch, tmp_path / "child", "sitecustomize", CHILD, PASSWORD=PASSWORD)
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {
                "t": {"type": "file", "format": "csv", "path": "d.csv", "has_header": True}
            },
            "tables": [{"name": "t", "columns": [{"name": "a", "strategy": "passthrough"}]}],
            "targets": {"t": {"type": "file", "format": "csv", "path": "o.csv"}},
        }
    ).model_dump()

    result = run_pipeline_isolated(
        config,
        {"t": pa.table({"a": ["x"]})},
        engine_version="0.0.0",
        output_dir=tmp_path / "out",
    )

    assert not result.success
    assert result.reason is not None and str(result.reason.code) == "source_file.empty"
    assert not hasattr(result, "table")
    assert PASSWORD not in f"{result.error} {result.reason.to_payload()}"
