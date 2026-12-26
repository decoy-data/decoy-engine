"""A Parquet file gives the columns of its footer whatever its folders are named.

PyArrow and DuckDB read a `key=value` folder in a file path as a Hive partition column. A
source is one file, so no read of it may.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, fileaccess, parse_pipeline_config, run_pipeline
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.profile import build_lazy_source

_FOLDERS = ["dt=2026-01-01", "id=7"]  # a new name, and a name the file already has


def _file(tmp_path: Path, folder: str) -> str:
    (tmp_path / folder).mkdir()
    path = str(tmp_path / folder / "a.parquet")
    pq.write_table(pa.table({"id": [1, 2, 3], "name": ["a", "b", "c"]}), path)
    return path


def _expected() -> dict[str, list[Any]]:
    return {"id": [1, 2, 3], "name": ["a", "b", "c"]}


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize("read", ["read_table", "read_unique_table", "read_staged_table"])
def test_an_adapter_read_gives_the_footer_columns(tmp_path: Path, folder: str, read: str) -> None:
    handle = fileaccess.engine_handle(_file(tmp_path, folder))
    assert getattr(arrow_adapter, read)(handle).to_pydict() == _expected()


@pytest.mark.parametrize("folder", _FOLDERS)
def test_a_lazy_source_gives_the_footer_columns(tmp_path: Path, folder: str) -> None:
    source = build_lazy_source(
        "t", {"type": "file", "format": "parquet", "path": _file(tmp_path, folder)}
    )
    assert source is not None
    assert source.schema.names == ["id", "name"]
    assert source.to_table().to_pydict() == _expected()
    assert source.to_table(columns=["name"]).column_names == ["name"]
    opened = source.open_batches(2)
    assert pa.Table.from_batches(list(opened.batches)).to_pydict() == _expected()


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize("mode", ["full_frame", "sequential", "out_of_core"])
def test_a_run_outputs_the_footer_columns(tmp_path: Path, folder: str, mode: str) -> None:
    path = _file(tmp_path, folder)
    config = parse_pipeline_config(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {"t": {"type": "file", "format": "parquet", "path": path}},
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {"name": "id", "strategy": "passthrough"},
                        {"name": "name", "strategy": "passthrough"},
                    ],
                }
            ],
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
        }
    ).model_dump()
    result = run_pipeline(
        config,
        {"t": build_lazy_source("t", config["sources"]["t"])},
        engine_version="x",
        execution_mode=mode,
        tuning=RunTuning(resident_fallback=True),
    )
    assert result.outputs["t"].to_pydict() == _expected()
