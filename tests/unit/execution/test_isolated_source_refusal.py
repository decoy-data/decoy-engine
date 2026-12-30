"""What a `source_file.*` refusal keeps across the isolated child process.

The child is handed tables, never a source file, so a CSV fault is met and raised in the caller.
A refusal that does arise in the child comes back as its reason: the result has no exception and no
table field, and the text holds no name."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import run_pipeline_isolated
from tests._child_module import install_child_module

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


def _config(source: Path) -> dict:
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {
                "t": {"type": "file", "format": "csv", "path": str(source), "has_header": True}
            },
            "tables": [{"name": "t", "columns": [{"name": "a", "strategy": "passthrough"}]}],
            "targets": {"t": {"type": "file", "format": "csv", "path": "o.csv"}},
        }
    ).model_dump()


def _run(tmp_path: Path, source: Path):
    return run_pipeline_isolated(
        _config(source),
        {"t": pa.table({"a": ["x"]})},
        engine_version="0.0.0",
        output_dir=tmp_path / "out",
    )


def test_a_refusal_in_the_child_keeps_its_reason_and_no_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_child_module(monkeypatch, tmp_path / "child", "sitecustomize", CHILD, PASSWORD=PASSWORD)
    source = tmp_path / "d.csv"
    source.write_bytes(b"a\nx\n")

    result = _run(tmp_path, source)

    assert result.outcome == "crashed"
    assert result.reason is not None and str(result.reason.code) == "source_file.empty"
    assert not hasattr(result, "table")
    assert PASSWORD not in f"{result.error} {result.reason.to_payload()}"


def test_a_source_the_caller_cannot_read_raises_there_with_its_table(tmp_path: Path) -> None:
    source = tmp_path / "d.csv"
    source.write_bytes(b"")

    with pytest.raises(PipelineValidationError) as raised:
        _run(tmp_path, source)

    assert (str(raised.value.code), raised.value.table) == ("source_file.empty", "t")
