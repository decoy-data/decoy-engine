"""S2a-1c-iii-a0: `scratch_arena()` and `connect_duckdb` take a `ScratchDir` or a path. The win32
stand-in is not a `ScratchDir`; both name it and use only its `local_path()`. Any other type is a
`TypeError` before any disk touch."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from decoy_engine.execution.out_of_core._duckdb import connect_duckdb
from decoy_engine.execution.out_of_core._scratch import scratch_arena
from decoy_engine.fileaccess import ScratchArena, ScratchDir, protected_scratch_dir
from decoy_engine.fileaccess._protected_dir import ProtectedDirUnsafe, Win32Scratch


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> None:
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "tmp"))


@pytest.mark.skipif(sys.platform == "win32", reason="the arena needs a POSIX host")
def test_a_scratch_dir_comes_back_unchanged() -> None:
    with ScratchArena.fresh() as arena:
        child = arena.create_dir("c")
        assert isinstance(child, ScratchDir)
        assert scratch_arena(child) is child


@pytest.mark.parametrize("wrong", ["text", b"bytes", 7, None])
def test_anything_but_a_scratch_dir_or_a_path_is_a_type_error(wrong: object) -> None:
    with pytest.raises(TypeError):
        scratch_arena(wrong)  # type: ignore[arg-type]


@pytest.mark.skipif(sys.platform == "win32", reason="a Path arm needs the POSIX arena")
def test_a_path_is_still_adopted(tmp_path: Path) -> None:
    with ScratchArena.fresh(under=tmp_path) as arena:
        child = Path(arena.local_path()) / "made"
        assert scratch_arena(child).local_path() == str(child)


def test_the_stand_in_comes_back_unchanged_and_is_not_a_scratch_dir() -> None:
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        stand_in = Win32Scratch(root)
        assert not isinstance(stand_in, ScratchDir)
        assert scratch_arena(stand_in) is stand_in


def test_a_live_issued_scan_child_is_accepted() -> None:
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        child = Win32Scratch(root).create_dir("r1")
        assert scratch_arena(child) is child
        assert child.spill_path() == child.local_path()


def test_a_stand_in_over_an_unissued_folder_is_refused_before_any_disk_touch(
    tmp_path: Path,
) -> None:
    pytest.importorskip("duckdb")
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    stand_in = Win32Scratch(shared)
    with pytest.raises(ProtectedDirUnsafe):
        scratch_arena(stand_in)
    with pytest.raises(ProtectedDirUnsafe):
        connect_duckdb(temp_dir=stand_in)
    assert os.listdir(shared) == []


def test_an_expired_or_missing_stand_in_folder_is_refused() -> None:
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        missing = Win32Scratch(root / "gone")
        with pytest.raises(ProtectedDirUnsafe):
            scratch_arena(missing)
        child = Win32Scratch(root).create_dir("r1")
    with pytest.raises(ProtectedDirUnsafe):
        scratch_arena(child)


def test_a_link_inside_the_issued_root_is_refused(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("a symlink needs a privilege on Windows")
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        (root / "link").symlink_to(outside)
        with pytest.raises(ProtectedDirUnsafe):
            scratch_arena(Win32Scratch(root / "link"))


def test_connect_duckdb_spills_to_the_stand_ins_local_path() -> None:
    pytest.importorskip("duckdb")
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        stand_in = Win32Scratch(root)
        conn = connect_duckdb(temp_dir=stand_in, memory_limit="64MB")
        try:
            row = conn.execute("SELECT current_setting('temp_directory')").fetchone()
        finally:
            conn.close()
        assert row is not None and os.path.samefile(row[0], stand_in.local_path())


@pytest.mark.skipif(sys.platform == "win32", reason="the arena needs a POSIX host")
def test_connect_duckdb_spills_into_an_arena_child() -> None:
    pytest.importorskip("duckdb")
    with ScratchArena.fresh() as arena:
        child = arena.create_dir("spill")
        conn = connect_duckdb(temp_dir=child)
        try:
            row = conn.execute("SELECT current_setting('temp_directory')").fetchone()
        finally:
            conn.close()
        assert row is not None and Path(row[0]) == Path(child.local_path())
