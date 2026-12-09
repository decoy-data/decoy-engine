"""S2a-1c-iii-a0: the win32 stand-in is not a `ScratchDir`, and the arena is both protocols.

The stand-in keeps main's two methods (`create_dir`, `local_path`). It is built over a protected
directory directly, so these cells run on every host. The Windows chain widens it later. All
values are made up."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from decoy_engine import fileaccess
from decoy_engine.fileaccess import (
    ScratchArena,
    ScratchDir,
    ScratchScope,
    protected_scratch_dir,
)
from decoy_engine.fileaccess import _scratch as scratch_mod
from decoy_engine.fileaccess._protected_dir import Win32Scratch


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(root))
    return root


def test_the_stand_in_is_not_a_scratch_dir_or_scope() -> None:
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        stand_in = Win32Scratch(root)
        assert not isinstance(stand_in, ScratchDir)
        assert not isinstance(stand_in.create_dir("c"), ScratchDir)
        assert not isinstance(stand_in, ScratchScope)


@pytest.mark.skipif(os.name == "nt", reason="the arena needs a POSIX host in this release")
def test_the_arena_satisfies_both_protocols() -> None:
    with ScratchArena.fresh() as arena:
        assert isinstance(arena, ScratchDir) and isinstance(arena, ScratchScope)
        assert isinstance(arena.create_dir("c"), ScratchDir)
        assert arena.display == "engine.scratch" and arena.strict is True


def test_stage_child_on_the_stand_in_works_and_the_tree_goes_at_stage_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scratch_mod, "_arena_supported", lambda: False)
    with fileaccess.stage_scratch(win32_stand_in=True) as stage:
        child = fileaccess.stage_child(stage, "keys")
        (child / "k").write_bytes(b"x")
        top = child.parent
        assert child.is_dir() and child.parent.parent == fileaccess.scratch_root()
    assert not top.exists()
