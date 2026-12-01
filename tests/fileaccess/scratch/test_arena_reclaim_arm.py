"""F26 E3a-2: the one arm that removes an arena (plan 74 revision 10, G3 and G1 exceptions).

Prove, clear the tree but the root marker, rename to the reclaim name, unlink the marker, `rmdir`
the reclaim name, release the lock. The owner runs it; the sweep (E3b) will too. Cells: AT-E12
(owner residue at each kill point), AT-E15 and AT-E17 (the empty-only fallback called directly),
AT-E20 (the reclaim name already exists), AT-E22 (the owner keeps its lock through the final
`rmdir`), AT-OWN (a failed rename is RETAINED). Kill cells use a real child stopped at a barrier.
"""

from __future__ import annotations

import errno
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.fileaccess import ScratchArena, _fdtree, _scratch
from decoy_engine.fileaccess._scratch_reports import CleanupReport, Disposition
from tests.fileaccess.publication._reclaim_support import snapshot
from tests.fileaccess.scratch.test_walker_allowlist import _HOLDER, Child

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX liveness lock"),
    pytest.mark.serial,
]
FINAL, RECLAIM = "decoy-arena-v1-", "._decoy_arena_reclaim_"
MARKER = ".decoy-arena"
MAGIC = b"decoy-arena-v1:"

# The child owns an arena with three files and a subdirectory, then reclaims it. `argv[2]` names
# the point at which it stops and prints `at`; the parent kills it there.
_OWNER = """
import os, sys
from decoy_engine.fileaccess import _fdtree, _scratch, ScratchArena

point = sys.argv[2]
arena = ScratchArena.fresh(under=sys.argv[1])
for name in ("a", "b", "c"):
    os.close(arena.create_file(name))
os.close(arena.create_dir("d").create_file("e"))
print(os.path.basename(arena.local_path()), flush=True)

def stop():
    print("at", flush=True)
    sys.stdin.readline()

def after(fn):
    def wrapped(*args, **kwargs):
        result = fn(*args, **kwargs)
        stop()
        return result
    return wrapped

if point == "before_walk":
    walk = _scratch._rmtree_fd
    _scratch._rmtree_fd = lambda *a, **k: (stop(), walk(*a, **k))[1]
elif point == "mid_walk":
    walk, real = _scratch._rmtree_fd, os.unlink
    def counted(*a, **k):
        counted.n += 1
        if counted.n == 2:
            stop()
        return real(*a, **k)
    counted.n = 0
    def midwalk(*a, **k):
        os.unlink = counted
        try:
            return walk(*a, **k)
        finally:
            os.unlink = real
    _scratch._rmtree_fd = midwalk
elif point == "after_walk":
    rename = _scratch._rename
    _scratch._rename = lambda *a, **k: (stop(), rename(*a, **k))[1]
elif point == "after_rename":
    _scratch._rename = after(_scratch._rename)
elif point == "after_marker_unlink":
    _scratch._unlink = after(_scratch._unlink)
arena.reclaim()
"""
_PROBE = """
import os, sys
from decoy_engine.fileaccess import _scratch
base = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY)
fd = os.open(sys.argv[2], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=base)
print(_scratch._rmdir_empty_held(base, sys.argv[2], fd))
"""


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def _names(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir())


def _held(root: Path, name: str) -> tuple[int, int]:
    """`(scope fd, entry fd)` for the arena-named directory `name` under `root`."""
    scope = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    return scope, os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=scope)


def _fallback(root: Path, name: str) -> str:
    scope, fd = _held(root, name)
    try:
        return _scratch._rmdir_empty_held(scope, name, fd)
    finally:
        os.close(fd)
        os.close(scope)


def _tree(path: Path) -> list[str]:
    return sorted(str(p.relative_to(path)) for p in path.rglob("*"))


# -- AT-E12: the residue a killed owner leaves is exactly what the next sweep can finish ---------


@pytest.mark.parametrize(
    "point", ["before_walk", "mid_walk", "after_walk", "after_rename", "after_marker_unlink"]
)
def test_owner_kill_residue(temp_root: Path, point: str) -> None:
    with Child(_OWNER, str(temp_root), point) as owner:  # `first` is the arena's name
        assert owner.proc.stdout is not None
        assert owner.proc.stdout.readline().strip() == "at"
        token = owner.first.removeprefix(FINAL)
        renamed = point in ("after_rename", "after_marker_unlink")
        left = temp_root / (RECLAIM + token if renamed else owner.first)
    # the child is dead: its lock is gone
    assert _names(temp_root) == [left.name]
    held_marker = (left / MARKER).is_file()
    everything = _tree(left)
    if point == "before_walk":
        assert held_marker and len(everything) == 6  # a, b, c, d, d/e, marker
    elif point == "mid_walk":
        assert held_marker and 1 < len(everything) < 6
    elif point == "after_walk":
        assert everything == [MARKER]
    elif point == "after_rename":
        assert everything == [MARKER] and left.name.startswith(RECLAIM)
    else:
        assert everything == [] and left.name.startswith(RECLAIM)
        assert _fallback(temp_root, left.name) == "removed"
        assert _names(temp_root) == []


# -- AT-E15 and AT-E17: the empty-only fallback --------------------------------------------------


def _plant(root: Path, name: str, defect: str, token: str) -> Path:
    path = root / name
    path.mkdir()
    (path / "a").write_bytes(b"data-a")
    marker = path / MARKER
    if defect == "wrong_magic":
        marker.write_bytes(b"decoy-arena-v0:" + token.encode() + b"\n")
    elif defect == "wrong_token":
        marker.write_bytes(MAGIC + secrets.token_hex(8).encode() + b"\n")
    elif defect == "symlink":
        (path / "real").write_bytes(MAGIC + token.encode() + b"\n")
        marker.symlink_to("real")
    elif defect != "missing":
        marker.write_bytes(MAGIC + token.encode() + b"\n")
    if defect not in ("missing", "symlink"):
        os.chmod(marker, 0o644 if defect == "wrong_mode" else 0o600)
    os.chmod(path, 0o700)
    return path


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
@pytest.mark.parametrize(
    "defect", ["missing", "wrong_magic", "wrong_token", "symlink", "wrong_mode"]
)
def test_arena_name_without_proof_is_kept(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, defect: str
) -> None:
    token = secrets.token_hex(8)
    path = _plant(temp_root, prefix + token, defect, token)
    before = snapshot(path)
    calls: list[str] = []
    walk = _fdtree._rmtree_fd
    monkeypatch.setattr(
        _fdtree, "_rmtree_fd", lambda *a, **k: calls.append("walk") or walk(*a, **k)
    )
    real_unlink = os.unlink
    monkeypatch.setattr(
        os, "unlink", lambda *a, **k: calls.append("unlink") or real_unlink(*a, **k)
    )
    for _ in range(2):
        assert _fallback(temp_root, path.name) == "kept"
    assert snapshot(path) == before and calls == []


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
def test_empty_arena_name_is_removed_without_recursion(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    path = temp_root / (prefix + secrets.token_hex(8))
    path.mkdir(mode=0o700)
    os.chmod(path, 0o700)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("the empty-only fallback never walks a tree")

    monkeypatch.setattr(_fdtree, "_rmtree_fd", refuse)
    assert _fallback(temp_root, path.name) == "removed"
    assert not path.exists()


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
def test_empty_arena_name_held_by_a_peer_is_live(temp_root: Path, prefix: str) -> None:
    path = temp_root / (prefix + secrets.token_hex(8))
    path.mkdir()
    os.chmod(path, 0o700)
    with Child(_HOLDER, str(path)):
        assert _fallback(temp_root, path.name) == "live"
    assert path.is_dir()


# -- AT-E20: the reclaim name already exists -----------------------------------------------------


@pytest.mark.parametrize("kind", ["non_empty", "empty"])
def test_reclaim_rename_collision(temp_root: Path, kind: str) -> None:
    arena = ScratchArena.fresh()
    final = Path(arena.local_path())
    dest = temp_root / (RECLAIM + final.name.removeprefix(FINAL))
    dest.mkdir()
    if kind == "non_empty":
        (dest / "keep").write_bytes(b"destination")
    before = snapshot(dest)
    os.close(arena.create_file("f"))
    report = arena.reclaim()
    if kind == "empty":
        assert report.disposition is Disposition.REMOVED and _names(temp_root) == []
    else:
        assert report.disposition is Disposition.RETAINED
        assert (final / MARKER).is_file() and not (final / "f").exists()
        assert snapshot(dest) == before


# -- AT-E22: the owner holds its lock through the final rmdir ------------------------------------


def test_owner_keeps_lock_through_rmdir(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = ScratchArena.fresh()
    final = Path(arena.local_path())
    reclaim_name = RECLAIM + final.name.removeprefix(FINAL)
    seen: list[str] = []
    real = _scratch._rmdir

    def stopped(name: str, dir_fd: int) -> None:
        if name == reclaim_name:
            done = subprocess.run(  # noqa: S603 -- static argv: sys.executable and a literal script
                [sys.executable, "-c", _PROBE, str(temp_root), name],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            seen.append(done.stdout.strip())
        real(name, dir_fd)

    monkeypatch.setattr(_scratch, "_rmdir", stopped)
    assert arena.reclaim().disposition is Disposition.REMOVED
    assert seen == ["live"] and _names(temp_root) == []


# -- AT-OWN: a failed rename is RETAINED, never success -----------------------------------------


def test_owner_rename_failure_is_retained(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = ScratchArena.fresh()
    final = Path(arena.local_path())
    os.close(arena.create_file("f"))

    def refuse(src: str, dst: str, dir_fd: int) -> None:
        raise OSError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(_scratch, "_rename", refuse)
    report: CleanupReport = arena.reclaim()
    assert report.disposition is Disposition.RETAINED
    assert (final / MARKER).is_file() and _names(temp_root) == [final.name]


# -- R1 findings: the rename must hit the held directory, and the walk must keep the marker -------


def test_moved_arena_never_renames_another_entry(temp_root: Path) -> None:
    arena = ScratchArena.fresh()
    final = Path(arena.local_path())
    reclaim = temp_root / (RECLAIM + final.name.removeprefix(FINAL))
    os.rename(final, temp_root / "moved-aside")
    final.write_bytes(b"first")
    reclaim.write_bytes(b"second")
    assert arena.reclaim().disposition is Disposition.RETAINED
    assert final.read_bytes() == b"first" and reclaim.read_bytes() == b"second"


def test_walk_keeps_a_marker_the_listing_spells_differently(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arena = ScratchArena.fresh()
    os.close(arena.create_file("f"))
    real = os.scandir

    class _Entry:
        def __init__(self, entry: Any) -> None:
            self._entry = entry
            self.name = ".DECOY-ARENA" if entry.name == MARKER else entry.name

        def __getattr__(self, attr: str) -> Any:
            return getattr(self._entry, attr)

    class _Listing:
        def __init__(self, scan: Any) -> None:
            self._scan = scan

        def __enter__(self) -> list[_Entry]:
            return [_Entry(e) for e in self._scan.__enter__()]

        def __exit__(self, *exc: Any) -> None:
            self._scan.__exit__(*exc)

    monkeypatch.setattr(_fdtree.os, "scandir", lambda fd: _Listing(real(fd)))
    assert arena.reclaim().disposition is Disposition.REMOVED
    assert _names(temp_root) == []
