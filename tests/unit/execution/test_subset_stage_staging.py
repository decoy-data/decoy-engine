"""AT-32: the one staging writer. Subset staging shares `stage_typed_sources` with declared casting."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.declared_casting import stage_typed_sources
from decoy_engine.profile._readers import LazySource


def _lazy(tmp_path: Path, rows: int = 30) -> LazySource:
    path = tmp_path / "src.parquet"
    pq.write_table(pa.table({"v": [f"v{i}" for i in range(rows)]}), path)
    return LazySource(path)


def _stage(tmp_path: Path, src: Any, **kw: Any) -> dict[str, Any]:
    root = tmp_path / "root"
    root.mkdir(mode=0o700, exist_ok=True)
    args: dict[str, Any] = {
        "batch_fn": lambda t, b, off: pa.Table.from_batches([b]),
        "empty_fn": lambda t, s: s.schema.empty_table(),
        "resident_fn": lambda t, v: v,
        "root": root,
        "batch_rows": 10,
        "stem": "subset",
    }
    args.update(kw)
    return stage_typed_sources(["t"], {"t": src}, **args)


def test_staged_file_is_0600_under_umask_000_and_named_by_stem(tmp_path: Path) -> None:
    old = os.umask(0)
    try:
        out = _stage(tmp_path, _lazy(tmp_path))
    finally:
        os.umask(old)
    path = Path(out["t"].path)
    assert path.name == "s0000.subset.parquet"
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_zero_row_source_gets_a_typed_empty_file(tmp_path: Path) -> None:
    out = _stage(tmp_path, _lazy(tmp_path, rows=0))
    assert out["t"].num_rows == 0 and out["t"].schema.names == ["v"]


def test_a_budget_failure_leaves_the_scope_to_clean_up(tmp_path: Path) -> None:
    from decoy_engine.execution._errors import ExecutionError

    with pytest.raises(ExecutionError) as info:
        _stage(tmp_path, _lazy(tmp_path), max_bytes=1)
    assert info.value.code == "out_of_core_temp_disk_exceeded"


def test_two_stems_never_share_a_file_name(tmp_path: Path) -> None:
    a = _stage(tmp_path, _lazy(tmp_path), stem="typed")
    b = _stage(tmp_path, _lazy(tmp_path), stem="subset")
    assert Path(a["t"].path) != Path(b["t"].path)


class _CountingDir:
    """A minimal `ScratchDir` that is not a `ScratchArena`: it delegates to a real arena child,
    so the writer and reader are real, and counts the adapter's file creates."""

    display = "engine.scratch"
    strict = True

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.created: list[str] = []

    def create_file(self, component: str) -> int:
        self.created.append(component)
        return self._inner.create_file(component)

    def local_path(self, component: str | None = None) -> str:
        return self._inner.local_path(component)

    def create_dir(self, component: str) -> Any:
        return self._inner.create_dir(component)

    def remove_tree(self, component: str) -> Any:
        return self._inner.remove_tree(component)

    def reader(self) -> Any:
        return self._inner.reader()


def _stage_through(scratch_dir: Any, src: Any) -> dict[str, Any]:
    return stage_typed_sources(
        ["t"],
        {"t": src},
        batch_fn=lambda t, b, off: pa.Table.from_batches([b]),
        empty_fn=lambda t, s: s.schema.empty_table(),
        resident_fn=lambda t, v: v,
        root=scratch_dir,
        batch_rows=10,
        stem="subset",
    )


@pytest.mark.parametrize(
    "backend",
    [
        "posix",
        pytest.param(
            "win32",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="the Windows lane"),
        ),
    ],
)
@pytest.mark.parametrize("rows", [0, 30])
def test_lazy_subset_source_reads_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str, rows: int
) -> None:
    """AT-17: an empty and a non-empty lazy subset source staged through a `ScratchDir`."""
    from decoy_engine.execution.out_of_core import _scratch
    from decoy_engine.fileaccess import stage_scratch

    def _forbidden(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("scratch_access_for must not be called for a ScratchDir")

    monkeypatch.setattr(_scratch, "scratch_access_for", _forbidden)
    src = _lazy(tmp_path, rows=rows)
    expected = pa.table({"v": [f"v{i}" for i in range(rows)]}, schema=src.schema)
    with stage_scratch(win32_stand_in=True) as stage:
        child = stage.create_dir("subset")
        target: Any = _CountingDir(child) if backend == "posix" else child
        out = _stage_through(target, src)
        batches = list(out["t"].iter_batches(10))
        got = pa.Table.from_batches(batches, schema=expected.schema)
        assert got.equals(expected)
        assert out["t"].num_rows == rows
        if backend == "posix":
            assert target.created == ["s0000.subset.parquet"]


class _RelativeOnlyReader:
    """A reader that holds the `ScratchDir.reader()` contract: relative components only."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def _check(self, req: Any) -> None:
        if os.path.isabs(str(req.locator)):
            raise AssertionError("an absolute locator reached a ScratchDir reader")

    def open_read(self, req: Any) -> Any:
        self._check(req)
        return self._inner.open_read(req)

    def stat(self, req: Any) -> Any:
        self._check(req)
        return self._inner.stat(req)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _StrictDir(_CountingDir):
    def reader(self) -> Any:
        return _RelativeOnlyReader(self._inner.reader())


def test_a_strict_scratch_dir_reader_gets_a_relative_component(tmp_path: Path) -> None:
    from decoy_engine.fileaccess import stage_scratch

    src = _lazy(tmp_path, rows=30)
    with stage_scratch(win32_stand_in=True) as stage:
        out = _stage_through(_StrictDir(stage.create_dir("subset")), src)
        assert not Path(out["t"].path).is_absolute()
        assert out["t"].num_rows == 30
        assert sum(b.num_rows for b in out["t"].iter_batches(10)) == 30


def test_the_subset_scope_reads_staged_files_without_the_legacy_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M-16: the production caller hands the stage child, not `Path(child.local_path())`."""
    from decoy_engine import run_pipeline
    from decoy_engine.execution.out_of_core import _scratch
    from tests.unit.execution import _subset_run_support as sup

    def trapped(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("scratch_access_for reached from the subset stage")

    monkeypatch.setenv(sup.VAR, "ab" * 32)
    cfg, _, lazy = sup.job(tmp_path)
    monkeypatch.setattr(_scratch, "scratch_access_for", trapped)
    out = run_pipeline(cfg, lazy, engine_version="t")
    assert out.outputs
