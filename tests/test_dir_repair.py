"""`repair_dir_modes` reopens an unreadable nested tree and stays inside it."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from tests._dir_repair import repair_dir_modes

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX directory modes")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def test_repairs_unreadable_nested_dirs_and_spares_symlink_target(tmp_path: Path) -> None:
    tree = tmp_path / "tree"
    (tree / "a" / "b").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (tree / "a" / "link").symlink_to(outside, target_is_directory=True)
    os.chmod(outside, 0o500)
    os.chmod(tree / "a" / "b", 0o000)
    os.chmod(tree / "a", 0o000)
    os.chmod(tree, 0o000)
    try:
        repair_dir_modes(tree)
        assert [_mode(p) & 0o700 for p in (tree, tree / "a", tree / "a" / "b")] == [0o700] * 3
        assert _mode(outside) == 0o500  # the link target is not followed
    finally:
        os.chmod(outside, 0o700)
        for p in (tree, tree / "a", tree / "a" / "b"):
            os.chmod(p, 0o700)
