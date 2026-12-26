"""A job whose mask tables hold no rows runs as it does with the capacity probe off."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import _probe
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.execution.pipeline._run_tuning import RunTuning

_TYPES: dict[str, tuple[pa.DataType, Any]] = {
    "dictionary": (pa.dictionary(pa.int32(), pa.string()), "v"),
    "struct": (pa.struct([("a", pa.int64())]), {"a": 1}),
    "list": (pa.list_(pa.int64()), [1]),
}
_MODES = ("auto", "full_frame", "sequential", "out_of_core")


def _job(tmp_path: Path, kind: str, rows: dict[str, int], *, linked: bool) -> tuple[dict, dict]:
    data_type, value = _TYPES[kind]
    keys = {"p": "id", "c": "pid"}
    tables = {
        name: pa.table(
            {
                keys[name]: pa.array([str(i) for i in range(n)], pa.string()),
                "x": pa.array([value] * n, data_type),
            }
        )
        for name, n in rows.items()
    }
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in tables
        },
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}_out.parquet")}
            for n in tables
        },
        "tables": [
            {
                "name": n,
                "columns": [
                    {"name": keys[n], "strategy": "passthrough"},
                    {"name": "x", "strategy": "passthrough"},
                ],
            }
            for n in tables
        ],
    }
    if linked:
        config["relationships"] = [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ]
    return config, tables


def _assert_same_as_probe_off(config: dict, tables: dict, mode: str) -> None:
    probed = run_pipeline(config, tables, engine_version="test", execution_mode=mode)
    unprobed = run_pipeline(
        config,
        tables,
        engine_version="test",
        execution_mode=mode,
        tuning=RunTuning(probe_routing=False),
    )
    assert set(probed.outputs) == set(tables)
    for name, source in tables.items():
        assert probed.outputs[name].num_rows == source.num_rows
        assert probed.outputs[name].schema.equals(unprobed.outputs[name].schema)


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("kind", _TYPES)
def test_linked_empty_tables_complete(tmp_path: Path, kind: str, mode: str) -> None:
    config, tables = _job(tmp_path, kind, {"p": 0, "c": 0}, linked=True)
    _assert_same_as_probe_off(config, tables, mode)


@pytest.mark.parametrize("mode", ["auto", "full_frame"])
@pytest.mark.parametrize("names", [("p",), ("p", "c")], ids=["one_table", "two_unlinked"])
@pytest.mark.parametrize("kind", _TYPES)
def test_unlinked_empty_tables_complete(
    tmp_path: Path, kind: str, names: tuple[str, ...], mode: str
) -> None:
    config, tables = _job(tmp_path, kind, dict.fromkeys(names, 0), linked=False)
    _assert_same_as_probe_off(config, tables, mode)


@pytest.mark.parametrize("mode", _MODES)
@pytest.mark.parametrize("rows", [{"p": 0, "c": 3}, {"p": 3, "c": 0}], ids=["empty_p", "empty_c"])
@pytest.mark.parametrize("kind", _TYPES)
def test_one_empty_table_completes(
    tmp_path: Path, kind: str, rows: dict[str, int], mode: str
) -> None:
    config, tables = _job(tmp_path, kind, rows, linked=True)
    _assert_same_as_probe_off(config, tables, mode)


def test_one_empty_table_leaves_the_probe_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    measured: list[int] = []
    real = _probe.probe_peak_bytes

    def _spy(*args: Any, **kwargs: Any) -> _probe.ProbeResult:
        measured.append(kwargs["target_rows"])
        return real(*args, **kwargs)

    monkeypatch.setattr(_probe, "probe_peak_bytes", _spy)
    config, tables = _job(tmp_path, "dictionary", {"p": 0, "c": 3}, linked=True)
    run_pipeline(config, tables, engine_version="test", execution_mode="auto")
    assert measured == [3]
