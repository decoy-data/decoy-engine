"""One repair walk for directories a test left without owner bits.

A case under a restrictive umask can leave a directory the owner cannot search, so pytest's
`tmp_path` cleanup and the gates script's `rm -rf` fail and the tree stays behind. The walk
repairs directories only, parent first (a child cannot be listed until its parent is
searchable), and never follows a symlink, so a link out of the tree cannot change a mode
outside it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest


def repair_dir_modes(root: Path) -> None:
    """Give the owner rwx on `root` and on every real directory beneath it."""
    mode = os.lstat(root).st_mode
    if os.path.islink(root) or not os.path.isdir(root):
        return
    os.chmod(root, mode | 0o700)
    with os.scandir(root) as entries:
        children = [e.path for e in entries if e.is_dir(follow_symlinks=False)]
    for child in children:
        repair_dir_modes(Path(child))


@pytest.fixture
def repaired_tmp_tree(tmp_path: Path) -> Iterator[Path]:
    """Repair `tmp_path` directory modes at teardown, whether the test passed or not."""
    try:
        yield tmp_path
    finally:
        repair_dir_modes(tmp_path)
