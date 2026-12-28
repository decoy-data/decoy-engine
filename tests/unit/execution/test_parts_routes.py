"""A source with `parts` masks as one file of the same rows does, on every route."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.profile import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.profile import _parts_support as s

_STATELESS = [
    {
        "name": "t",
        "columns": [
            s.column("id", "hash", namespace="ns_id"),
            s.column("n", "passthrough"),
            s.column("cat", "redact"),
        ],
    }
]


def _one(folder: Path, single: Path, out: Path, tables: list[Any], parts: bool) -> dict[str, Any]:
    path = folder if parts else single
    return s.config({"t": s.descriptor(path, parts=parts)}, tables, out)


def _family(tmp_path: Path, parts: bool) -> dict[str, Any]:
    keys = [f"k{i:05d}" for i in range(30)]
    parent = pa.table({"id": keys, "name": [f"n{i}" for i in range(30)]})
    child = pa.table({"owner": keys * 3, "v": list(range(90))})
    sources = {}
    for name, data in (("parent", parent), ("child", child)):
        folder, single = s.write_both(tmp_path, name, data)
        sources[name] = s.descriptor(folder if parts else single, parts=parts)
    return s.config(
        sources,
        [
            {
                "name": "parent",
                "columns": [
                    s.column("id", "hash", namespace="ns_id"),
                    s.column("name", "redact"),
                ],
            },
            {
                "name": "child",
                "columns": [
                    s.column("owner", "hash", namespace="ns_id"),
                    s.column("v", "passthrough"),
                ],
            },
        ],
        tmp_path / "out",
        relationships=[
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["owner"]}],
                "orphan_policy": "remap",
                "namespace": "ns_id",
            }
        ],
    )


def _lazy(cfg: dict[str, Any]) -> dict[str, Any]:
    return {name: build_lazy_source(name, d) for name, d in cfg["sources"].items()}


def _delivered(cfg: dict[str, Any], target: Path, **options: Any) -> tuple[Any, dict[str, bytes]]:
    result = run_pipeline(
        cfg,
        _lazy(cfg),
        sink=ParquetTransactionalSink(target),
        engine_version="t",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **options,
    )
    if result.outputs:  # a route that returns its outputs: deliver them here
        target.mkdir()
        for name, data in result.outputs.items():
            pq.write_table(data, target / f"{name}.parquet")
    files = {p.name: p.read_bytes() for p in sorted(target.glob("*.parquet"))}
    assert sorted(files) == sorted(f"{name}.parquet" for name in cfg["sources"])
    return result, files


_ROUTES: dict[str, tuple[str, dict[str, Any]]] = {
    "full_frame": ("one", {"execution_mode": "full_frame", "auto_chunk": False}),
    "chunked-37": ("flat", {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 37}),
    "chunked-7": ("flat", {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 7}),
    "stream": ("flat", {"execution_mode": "stream", "chunk_size_rows": 10}),
    "sequential": ("family", {"execution_mode": "sequential"}),
    "out_of_core": ("family", {"execution_mode": "out_of_core"}),
    "full_frame-fk": ("family", {"execution_mode": "full_frame"}),
}


@pytest.mark.parametrize("route", sorted(_ROUTES))
def test_each_route_delivers_the_bytes_of_the_one_file(route: str, tmp_path: Path) -> None:
    kind, options = _ROUTES[route]
    delivered = []
    for parts in (True, False):
        base = tmp_path / str(parts)
        base.mkdir()
        if kind == "family":
            cfg = _family(base, parts)
        else:
            folder, single = s.write_both(base, "t", s.table(200))
            tables = s.ONE_TABLE if kind == "one" else _STATELESS
            cfg = _one(folder, single, base / "out", tables, parts)
        delivered.append(_delivered(cfg, base / "delivered", **options))
    (parts_result, parts_files), (single_result, single_files) = delivered
    assert parts_files == single_files
    assert [w.code for w in parts_result.warnings] == [w.code for w in single_result.warnings]
    if "execution_mode" in options:
        ran = parts_result.quality_metrics["execution"]["execution_mode"]
        assert ran == single_result.quality_metrics["execution"]["execution_mode"]


def test_the_native_entry_takes_the_batches_of_the_parts(tmp_path: Path) -> None:
    folder, single = s.write_both(tmp_path, "t", s.table(200))
    outputs = []
    for parts in (True, False):
        cfg = _one(folder, single, tmp_path / "out", _STATELESS, parts)
        batches = _lazy(cfg)["t"].iter_batches(23)
        chunks = run_mask_chunked(
            cfg,
            (pa.Table.from_batches([b]) for b in batches),
            table="t",
            engine_version="t",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
        outputs.append(pa.concat_tables(list(chunks)))
    assert outputs[0].equals(outputs[1], check_metadata=True)


def test_one_part_masks_as_that_file_by_its_own_path(tmp_path: Path) -> None:
    folder = tmp_path / "d"
    folder.mkdir()
    pq.write_table(s.table(), folder / "only.parquet")
    results = []
    for parts, path in ((True, folder), (False, folder / "only.parquet")):
        cfg = s.config({"t": s.descriptor(path, parts=parts)}, s.ONE_TABLE, tmp_path / "out")
        results.append(_delivered(cfg, tmp_path / str(parts)))
    (parts_result, parts_files), (file_result, file_files) = results
    assert parts_files == file_files
    assert parts_result.quality_metrics == file_result.quality_metrics


def test_a_renamed_part_keeps_what_a_value_keys(tmp_path: Path) -> None:
    folder = s.write_folder(tmp_path / "d", s.table())
    cfg = s.config({"t": s.descriptor(folder, parts=True)}, s.ONE_TABLE, tmp_path / "out")

    def masked() -> dict[str, tuple[str, str]]:
        result = run_pipeline(
            cfg, _lazy(cfg), engine_version="t", key_provider=THROWAWAY_KEY_PROVIDER
        )
        out = result.outputs["t"].to_pydict()
        return dict(zip(out["n"], zip(out["id"], out["cat"], strict=True), strict=True))

    before = masked()
    (folder / "part-000.parquet").rename(folder / "part-999.parquet")
    after = masked()
    keyed = [n for n in before if n is not None]
    assert all(before[n][0] == after[n][0] for n in keyed)
    assert any(before[n][1] != after[n][1] for n in keyed)
