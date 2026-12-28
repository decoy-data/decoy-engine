"""A Parquet source delivers the columns of its file; a folder name adds none.

PyArrow and DuckDB can read a `key=value` folder in a file path as a Hive partition column. A
source is one file, so no read of it may.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, fileaccess, parse_pipeline_config, run_pipeline
from decoy_engine.data_discovery import run_discovery_sql
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.profiling.scan_set import scan_sources
from decoy_engine.subset._inputs import ParquetPathInput
from decoy_engine.subset._types import SubsetSource

# A new column name, and a name the file already holds with other values.
_FOLDERS = ["dt=2026-01-01", "id=7"]
_PARENT = {"id": [1, 2, 3], "name": ["a", "b", "c"]}
_CHILD = {"id": [10, 11], "parent_id": [3, 1]}


def _file(root: Path, folder: str, stem: str, data: dict[str, list[Any]]) -> str:
    (root / folder).mkdir(parents=True, exist_ok=True)
    path = str(root / folder / f"{stem}.parquet")
    pq.write_table(pa.table(data), path)
    return path


def _source(path: str) -> dict[str, str]:
    return {"type": "file", "format": "parquet", "path": path}


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize("read", ["read_table", "read_unique_table", "read_staged_table"])
def test_an_adapter_read_gives_the_file_columns(tmp_path: Path, folder: str, read: str) -> None:
    handle = fileaccess.engine_handle(_file(tmp_path, folder, "a", _PARENT))
    assert getattr(arrow_adapter, read)(handle).to_pydict() == _PARENT


@pytest.mark.parametrize("folder", _FOLDERS)
def test_a_lazy_source_gives_the_file_columns(tmp_path: Path, folder: str) -> None:
    source = build_lazy_source("t", _source(_file(tmp_path, folder, "a", _PARENT)))
    assert source is not None
    assert source.schema.names == ["id", "name"]
    assert source.to_table().to_pydict() == _PARENT
    assert source.to_table(columns=["name"]).column_names == ["name"]
    opened = source.open_batches(2)
    assert pa.Table.from_batches(list(opened.batches)).to_pydict() == _PARENT


def _config(root: Path, folder: str, *, related: bool) -> dict[str, Any]:
    data = {"p": _PARENT, "c": _CHILD} if related else {"p": _PARENT}
    key = {"strategy": "hash", "namespace": "n"}
    columns = {
        "p": [{"name": "id", **key}, {"name": "name", "strategy": "passthrough"}],
        "c": [{"name": "id", "strategy": "passthrough"}, {"name": "parent_id", **key}],
    }
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {t: _source(_file(root, folder, t, data[t])) for t in data},
        "tables": [{"name": t, "columns": columns[t]} for t in data],
        "targets": {t: _source(str(root / f"{t}_out.parquet")) for t in data},
    }
    if related:
        config["relationships"] = [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["parent_id"]}],
                "namespace": "n",
                "orphan_policy": "fail",
            }
        ]
    return parse_pipeline_config(config).model_dump()


def _run(config: dict[str, Any], mode: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The output tables and the name of the route that ran."""
    chunked = mode == "chunked"
    result = run_pipeline(
        config,
        {t: build_lazy_source(t, d) for t, d in config["sources"].items()},
        engine_version="x",
        execution_mode="auto" if chunked else mode,
        chunk_size_rows=2,
        auto_chunk_threshold_rows=1 if chunked else 100_000,
        tuning=RunTuning(resident_fallback=True),
    )
    outputs = {name: table.to_pydict() for name, table in result.outputs.items()}
    record = result.quality_metrics
    route = record.get("auto_chunk", {}).get("mode") or record["execution"]["execution_mode"]
    return outputs, route


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize(
    ("mode", "related"),
    [
        ("full_frame", False),
        ("chunked", False),
        ("full_frame", True),
        ("sequential", True),
        ("out_of_core", True),
    ],
)
def test_a_run_does_not_see_the_folder(
    tmp_path: Path, folder: str, mode: str, related: bool
) -> None:
    expected, _ = _run(_config(tmp_path, "plain", related=related), mode)
    outputs, route = _run(_config(tmp_path, folder, related=related), mode)
    assert route == mode
    assert outputs == expected
    assert [list(t) for t in outputs.values()] == [list(t) for t in expected.values()]


def test_an_out_of_core_run_in_a_named_scratch_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The key relation is read back from scratch files, so a temp folder adds nothing to it."""
    config = _config(tmp_path, "plain", related=True)
    expected, _ = _run(config, "out_of_core")
    # Named like the relation's own key column, so a column from the folder would replace it.
    scratch = tmp_path / "__decoy_fk_join_key=x"
    scratch.mkdir(mode=0o700)
    monkeypatch.setenv("TMPDIR", str(scratch))
    assert _run(config, "out_of_core")[0] == expected


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize("residency", ["bounded", "full"])
def test_a_profile_lists_the_file_columns(tmp_path: Path, folder: str, residency: str) -> None:
    config = _config(tmp_path, folder, related=True)
    profile = profile_source(config, residency=residency)
    assert {t.name: [c.name for c in t.columns] for t in profile.tables} == {
        "p": ["id", "name"],
        "c": ["id", "parent_id"],
    }


@pytest.mark.parametrize("folder", _FOLDERS)
@pytest.mark.parametrize("strategy", ["head", "random", "full"])
def test_a_scan_lists_the_file_columns(tmp_path: Path, folder: str, strategy: str) -> None:
    config = _config(tmp_path, folder, related=True)
    scan = scan_sources(config["sources"], strategy=strategy, relationships=config["relationships"])
    assert [[c.name for c in t.profile.fields] for t in scan.tables] == [
        ["id", "name"],
        ["id", "parent_id"],
    ]
    assert [c.orphan_rows for r in scan.relationships for c in r.children] == [0]


@pytest.mark.parametrize("folder", _FOLDERS)
def test_discovery_and_subset_reads_give_the_file_columns(tmp_path: Path, folder: str) -> None:
    path = _file(tmp_path, folder, "a", _PARENT)
    result = run_discovery_sql("SELECT * FROM t ORDER BY id", {"t": path})
    assert result.columns == ["id", "name"]
    assert [r["id"] for r in result.rows] == [1, 2, 3]
    subset = ParquetPathInput("t", SubsetSource(path=path, format="parquet"))
    assert list(subset.polars_schema) == ["id", "name"]
    assert subset.filtered_frame([0, 1, 2]).to_dict(as_series=False) == _PARENT
