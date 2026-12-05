"""G6-2: on a host with no scratch arena (win32) the work that needs no arena still runs, and the
work that needs one refuses typed, before any directory is made.

Each test fakes `_arena_supported` false and points TMPDIR at an empty directory it checks
afterwards. All values are made up."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution.pipeline.post_scan import PostScanGate
from decoy_engine.fileaccess import FileAccessUnavailable, _scratch
from decoy_engine.subset import sample_request
from decoy_engine.verification.postmask import run_post_mask
from decoy_engine.verification.postmask.fk_preservation import fk_findings
from tests.unit.execution import _sample_run_support as subset_sup

REL = {
    "parent": {"table": "p", "columns": ["id"]},
    "children": [{"table": "c", "columns": ["pid"]}],
    "orphan_policy": "preserve",
    "namespace": "ns",
}
INTEGRITY = {"version": 2, "tables": [], "post_scan": {"integrity": True}}


@pytest.fixture
def private(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setenv("TMPDIR", str(root))
    monkeypatch.setenv(subset_sup.VAR, "ab" * 32)
    monkeypatch.setattr(_scratch, "_arena_supported", lambda: False)
    return root


def _frames() -> dict[str, pd.DataFrame]:
    return {"p": pd.DataFrame({"id": ["a", "b"]}), "c": pd.DataFrame({"pid": ["a", "b"]})}


def test_run_post_mask_over_frames_with_no_keys_runs(private: Path) -> None:
    report = run_post_mask(_frames(), _frames(), config=INTEGRITY)
    assert report["fk_preservation"] == []
    assert list(private.iterdir()) == []


def test_the_resident_gate_column_suite_runs(private: Path) -> None:
    source = pa.table({"e": ["a@x.test", "b@x.test"]})
    gate = PostScanGate(
        {**INTEGRITY, "tables": [{"name": "t", "columns": []}]}, sources={"t": source}
    )
    gate.run_resident({"t": source}, {"t": source}, {"t": "mask"})
    gate.close()
    assert list(private.iterdir()) == []


def test_fk_findings_with_both_tables_of_an_edge_omitted_is_empty(private: Path) -> None:
    assert fk_findings({"relationships": [REL]}, {}, {}) == []
    assert list(private.iterdir()) == []


def test_run_post_mask_counting_a_declared_key_refuses_typed(private: Path) -> None:
    with pytest.raises(FileAccessUnavailable):
        run_post_mask(_frames(), _frames(), config={**INTEGRITY, "relationships": [REL]})
    assert list(private.iterdir()) == []


def _subset(tmp_path: Path, lazy: bool) -> Any:
    """An edgeless table, so no declared key sends the post-scan check to a DuckDB spill."""
    data = {"notes": subset_sup.chain()["notes"]}
    cfg, sources = subset_sup.build(tmp_path, data, [])
    return run_pipeline(
        cfg,
        sources if lazy else data,
        engine_version="t",
        subset_request=sample_request(cfg, rows=5),
    )


def test_an_all_resident_subset_runs(private: Path, tmp_path: Path) -> None:
    assert _subset(tmp_path, lazy=False).outputs["notes"].num_rows == 5
    assert list(private.iterdir()) == []


def test_a_lazy_subset_refuses_typed(private: Path, tmp_path: Path) -> None:
    with pytest.raises(FileAccessUnavailable):
        _subset(tmp_path, lazy=True)
    assert list(private.iterdir()) == []


def _fresh(path: Path) -> Any:
    return _scratch.ScratchArena.fresh()


def _adopt(path: Path) -> Any:
    return _scratch.ScratchArena._adopt(path / "missing" / "child")


def _scratch_arena(path: Path) -> Any:
    from decoy_engine.execution.out_of_core._scratch import scratch_arena

    return scratch_arena(path / "missing")


def _access_for(path: Path) -> Any:
    from decoy_engine.execution.out_of_core._scratch import scratch_access_for

    return scratch_access_for(path / "missing")


def _open_private(path: Path) -> Any:
    from decoy_engine.execution.out_of_core._scratch import open_private

    return open_private(path / "f")


def _precreate(path: Path) -> Any:
    from decoy_engine.execution.out_of_core._scratch import precreate_private

    return precreate_private(path / "f")


def _stager(path: Path) -> Any:
    from decoy_engine.execution.out_of_core import MaskedKeyStager

    stager = MaskedKeyStager(
        path / "s" / "t.parquet", columns=("k",), fixed_schema=pa.schema([("k", pa.int64())])
    )
    batch = pa.record_batch([pa.array([1])], names=["k"])
    stager.add(batch, batch)
    stager.close()


def _duckdb(path: Path) -> Any:
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    return connect_duckdb(temp_dir=path / "d")


def _default_stage(path: Path) -> Any:
    with _scratch.stage_scratch():
        raise AssertionError("yielded")


ENTRIES: dict[str, Callable[[Path], Any]] = {
    "fresh": _fresh,
    "adopt": _adopt,
    "scratch_arena": _scratch_arena,
    "scratch_access_for": _access_for,
    "open_private": _open_private,
    "precreate_private": _precreate,
    "masked_key_stager": _stager,
    "connect_duckdb": _duckdb,
    "default_stage_scratch": _default_stage,
}


@pytest.mark.parametrize("entry", sorted(ENTRIES))
def test_every_arena_entry_refuses_typed_and_creates_nothing(
    entry: str, private: Path, tmp_path: Path
) -> None:
    where = tmp_path / "caller"
    where.mkdir()
    with pytest.raises(FileAccessUnavailable):
        ENTRIES[entry](where)
    assert list(private.iterdir()) == [] and list(where.iterdir()) == []
