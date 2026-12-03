"""F26 E3b-2: `sweep_scratch(apply=True)` removes what is proved dead, through the one apply arm
of `_scratch`, and nothing else (plan 74 revision 11, section 3.1 step 8).

Cells: AT-E12 (residue of a killed owner or sweeper is finished, live and foreign arenas are left),
AT-E5a (a linked arena name), AT-E9b (value-free report), AT-E10b (a lock failure), AT-E13 (the
entry is swapped at the lock), AT-E15 (an arena name is not proof), AT-E17 (an empty arena name goes
by plain `rmdir`), AT-E18 (provenance limit), AT-E19 (a mount inside a dead arena), AT-E20 (the
reclaim name already exists), AT-E21 (nested arenas), AT-E22 (the owner keeps its lock through the
final `rmdir`), AT-E25 (a nested stage fails the sweep). Kill cells use real child processes.
"""

from __future__ import annotations

import errno
import fcntl
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.fileaccess import (
    ReclaimReport,
    ScratchArena,
    _fdtree,
    _reclaim,
    _scratch,
    sweep_scratch,
)
from decoy_engine.fileaccess._scratch_reports import Disposition
from tests.fileaccess.publication._reclaim_support import make_stage, snapshot
from tests.fileaccess.scratch._arena_support import FINAL, MARKER, RECLAIM, plant
from tests.fileaccess.scratch.test_arena_reclaim_arm import _OWNER
from tests.fileaccess.scratch.test_remove_tree_mounts import _table
from tests.fileaccess.scratch.test_scratch_sweep import _frozen, _only, _value_free
from tests.fileaccess.scratch.test_walker_allowlist import _HOLDER, _PEER, Child, _dead_arena

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX liveness lock"),
    pytest.mark.serial,
]
POINTS = ["before_walk", "mid_walk", "after_walk", "after_rename", "after_marker_unlink"]

# A sweeper child: it stops at `argv[2]` inside the apply arm, as `_OWNER` does inside the owner's.
# `argv[3]` is the name of the planted dead arena; the child prints it so the barrier is the same.
_SWEEPER = """
import os, sys
from decoy_engine.fileaccess import _scratch, sweep_scratch

point = sys.argv[2]
print(sys.argv[3], flush=True)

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
sweep_scratch(apply=True)
"""
_SWEEP_PROBE = """
from decoy_engine.fileaccess import sweep_scratch
report = sweep_scratch(apply=True)
print(report.live, report.removed, flush=True)
"""


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    monkeypatch.setenv("TMPDIR", str(root))  # a child process finds the same root
    return root


def _names(root: Path) -> list[str]:
    return sorted(p.name for p in root.iterdir())


# -- AT-E12: residue left at each kill point is finished by the next sweep -----------------------


@pytest.mark.parametrize("who", ["owner", "sweep"])
@pytest.mark.parametrize("point", POINTS)
def test_sweep_recovers_residue(temp_root: Path, who: str, point: str) -> None:
    if who == "owner":
        child = Child(_OWNER, str(temp_root), point)
    else:
        dead = plant(temp_root, files=("a", "b", "c"))
        child = Child(_SWEEPER, str(temp_root), point, dead.name)
    with child:
        assert child.proc.stdout is not None
        assert child.proc.stdout.readline().strip() == "at"
    assert len(_names(temp_root)) == 1  # the one residue, exactly
    _only(sweep_scratch(apply=True), removed=1)
    assert _names(temp_root) == []
    _only(sweep_scratch(apply=True))


def test_live_arena_is_never_renamed(temp_root: Path) -> None:
    with ScratchArena.fresh(under=temp_root) as arena:
        name = os.path.basename(arena.local_path())
        os.close(arena.create_file("f"))
        before = _frozen(temp_root)
        _only(sweep_scratch(apply=True), live=1)
        assert _frozen(temp_root) == before and _names(temp_root) == [name]


@pytest.mark.skipif(os.geteuid() != 0, reason="needs root to own a directory as another uid")
def test_foreign_arena_not_opened(temp_root: Path) -> None:
    path = plant(temp_root)
    os.chown(path, 65534, 65534)
    before = _frozen(temp_root)
    _only(sweep_scratch(apply=True), foreign=1)
    assert _frozen(temp_root) == before


@pytest.mark.skipif(os.geteuid() == 0, reason="the root-only cell covers a real other uid")
def test_foreign_arena_not_opened_nonroot(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = plant(temp_root)
    real_root = temp_root.resolve()
    monkeypatch.setattr(_reclaim, "scratch_root", lambda: real_root)
    monkeypatch.setattr(os, "geteuid", lambda: os.stat(path).st_uid + 1)
    opened: list[str] = []
    real_open = os.open

    def recording(target: Any, *args: Any, **kwargs: Any) -> int:
        if kwargs.get("dir_fd") is not None:
            opened.append(os.fspath(target))
        return real_open(target, *args, **kwargs)

    before = snapshot(path)
    monkeypatch.setattr(os, "open", recording)
    _only(sweep_scratch(apply=True), foreign=1)
    assert opened == [] and snapshot(path) == before


# -- AT-E5a: a link with an arena name is never followed -----------------------------------------


def test_arena_named_symlink_is_unproven(temp_root: Path, tmp_path: Path) -> None:
    target = plant(tmp_path)
    (temp_root / (FINAL + "0123456789abcdef")).symlink_to(target)
    before = snapshot(target)
    _only(sweep_scratch(apply=True), unproven=1)
    assert snapshot(target) == before and (temp_root / (FINAL + "0123456789abcdef")).is_symlink()


# -- AT-E9b: the report holds counts only --------------------------------------------------------


def test_sweep_report_value_free(temp_root: Path) -> None:
    plant(temp_root)
    held = plant(temp_root)  # dead, but a live arena of a child sits inside it: the walk stops
    with Child(_PEER, str(held)) as peer:
        report = sweep_scratch(apply=True)
        _value_free(report, peer.first, str(temp_root), held.name)
    _only(report, removed=1, failed=1)


# -- AT-E10b: a lock that cannot be taken is not liveness ----------------------------------------


@pytest.mark.parametrize("code", ["EBADF", "ENOLCK", "ENOTSUP", "EINVAL", "EIO"])
def test_sweep_lock_unavailable(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    plant(temp_root)
    plant(temp_root, FINAL, "missing", files=())
    number = getattr(errno, code)

    def refuse(fd: int, op: int) -> None:
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(fcntl, "flock", refuse)
    before = _frozen(temp_root)
    _only(sweep_scratch(apply=True), lock_unavailable=2)
    assert _frozen(temp_root) == before


# -- AT-E13: the entry is swapped between the open and the lock ----------------------------------


def test_entry_swapped_at_lock(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = plant(temp_root)
    moved = temp_root / "moved-away"
    real = _fdtree._try_exclusive

    def swapped(fd: int) -> str | None:
        os.rename(arena, moved)
        arena.mkdir(mode=0o700)
        (arena / "one").write_bytes(b"copy")
        (arena / MARKER).write_bytes((moved / MARKER).read_bytes())
        os.chmod(arena / MARKER, 0o600)
        return real(fd)

    monkeypatch.setattr(_fdtree, "_try_exclusive", swapped)
    _only(sweep_scratch(apply=True), unproven=1)
    monkeypatch.undo()
    assert (arena / "one").read_bytes() == b"copy" and (arena / MARKER).is_file()
    assert (moved / "a").read_bytes() == b"data-a" and (moved / MARKER).is_file()


def test_arena_publish_race(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = ScratchArena.fresh(under=temp_root)
    os.close(arena.create_file("f"))
    real = _fdtree._try_exclusive

    def owner_reclaims(fd: int) -> str | None:
        assert arena.reclaim().disposition is Disposition.REMOVED
        return real(fd)

    monkeypatch.setattr(_fdtree, "_try_exclusive", owner_reclaims)
    _only(sweep_scratch(apply=True), unproven=1)


# -- AT-E15: an arena name is not proof ----------------------------------------------------------


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
@pytest.mark.parametrize(
    "defect", ["missing", "wrong_magic", "wrong_token", "symlink", "wrong_mode"]
)
def test_arena_name_without_proof_is_kept(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, prefix: str, defect: str
) -> None:
    path = plant(temp_root, prefix, defect)
    before = snapshot(path)
    calls: list[str] = []
    walk = _fdtree._rmtree_fd
    real_unlink = os.unlink
    monkeypatch.setattr(
        _fdtree, "_rmtree_fd", lambda *a, **k: calls.append("walk") or walk(*a, **k)
    )
    monkeypatch.setattr(
        os, "unlink", lambda *a, **k: calls.append("unlink") or real_unlink(*a, **k)
    )
    for _ in range(2):
        _only(sweep_scratch(apply=True), kept=1)
    assert snapshot(path) == before and calls == []


# -- AT-E17: an empty arena name goes by plain rmdir ---------------------------------------------


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
def test_empty_arena_name_is_removed_without_recursion(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, prefix: str
) -> None:
    path = temp_root / (prefix + secrets.token_hex(8))
    path.mkdir()
    os.chmod(path, 0o700)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("an empty directory is never walked")

    monkeypatch.setattr(_fdtree, "_rmtree_fd", refuse)
    monkeypatch.setattr(_scratch, "_rmtree_fd", refuse)
    _only(sweep_scratch(apply=True), removed=1)
    assert not path.exists()


@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
def test_empty_arena_name_held_by_a_peer_is_live(temp_root: Path, prefix: str) -> None:
    path = temp_root / (prefix + secrets.token_hex(8))
    path.mkdir()
    os.chmod(path, 0o700)
    with Child(_HOLDER, str(path)):
        _only(sweep_scratch(apply=True), live=1)
    assert path.is_dir()


# -- AT-E18: the provenance limit ----------------------------------------------------------------


def test_copied_arena_with_another_token_is_kept(temp_root: Path) -> None:
    source = plant(temp_root, files=("a",))
    copy = temp_root / (FINAL + secrets.token_hex(8))
    os.rename(source, copy)  # same marker bytes, a name that no longer matches its token
    before = snapshot(copy)
    _only(sweep_scratch(apply=True), kept=1)
    assert snapshot(copy) == before


def test_hand_built_arena_with_a_correct_marker_is_removed(temp_root: Path) -> None:
    plant(temp_root)
    _only(sweep_scratch(apply=True), removed=1)
    assert _names(temp_root) == []


# -- AT-E19: a mount inside a dead arena ---------------------------------------------------------


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the mount table is Linux")
def test_mount_inside_dead_arena_retained(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = plant(temp_root, files=("a", "b"))
    mount = arena / "m"
    mount.mkdir()
    (mount / "kept").write_bytes(b"mounted data")
    before = snapshot(mount)
    point = str(temp_root.resolve() / arena.name / "m")
    monkeypatch.setattr(_fdtree, "_read_mount_table", lambda: _table("/", "/proc", point))
    real_scandir = os.scandir

    class _Listing:
        def __init__(self, entries: list[os.DirEntry[str]]) -> None:
            # every root file, the marker first among them, before the directory `m`
            self.entries = sorted(entries, key=lambda e: (e.is_dir(), e.name != MARKER))

        def __enter__(self) -> list[os.DirEntry[str]]:
            return self.entries

        def __exit__(self, *_exc: object) -> None:
            return None

    def scandir(fd: Any) -> _Listing:
        with real_scandir(fd) as found:
            return _Listing(list(found))

    monkeypatch.setattr(os, "scandir", scandir)
    _only(sweep_scratch(apply=True), failed=1)
    monkeypatch.undo()
    assert arena.is_dir() and (arena / MARKER).is_file()
    assert snapshot(mount) == before


# -- AT-E20: the reclaim name already exists -----------------------------------------------------


@pytest.mark.parametrize("kind", ["non_empty", "empty"])
def test_reclaim_rename_collision(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    arena = plant(temp_root)
    dest = temp_root / (RECLAIM + arena.name.removeprefix(FINAL))
    dest.mkdir(mode=0o700)
    os.chmod(dest, 0o700)
    if kind == "non_empty":
        (dest / "keep").write_bytes(b"destination")
    before = snapshot(dest)
    # The arena goes first, so the empty destination is replaced by its rename.
    monkeypatch.setattr(_reclaim, "_list", lambda scope: [arena.name, dest.name])
    report = sweep_scratch(apply=True)
    if kind == "empty":
        assert report.removed == 1 and _names(temp_root) == []
    else:
        _only(report, failed=1, kept=1)
        assert (arena / MARKER).is_file() and not (arena / "a").exists()
        assert snapshot(dest) == before


# -- AT-E21: nested arenas -----------------------------------------------------------------------


def test_live_nested_arena_fails_the_sweep(temp_root: Path) -> None:
    outer = plant(temp_root)
    with Child(_PEER, str(outer)) as peer:
        inner = outer / peer.first
        before = snapshot(inner)
        _only(sweep_scratch(apply=True), failed=1)
        assert (outer / MARKER).is_file() and snapshot(inner) == before
        assert (inner / "f").read_bytes() == b"inner"
        assert peer.ask() == "4"  # the inner owner still works
    _only(sweep_scratch(apply=True), removed=1)
    assert _names(temp_root) == []


def test_dead_nested_arena_is_cleared(temp_root: Path) -> None:
    outer = plant(temp_root)
    _dead_arena(outer)
    _only(sweep_scratch(apply=True), removed=1)
    assert _names(temp_root) == []


# -- AT-E22: the owner keeps its lock through the final rmdir ------------------------------------


def test_owner_keeps_lock_through_rmdir(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    arena = ScratchArena.fresh()
    reclaim_name = RECLAIM + os.path.basename(arena.local_path()).removeprefix(FINAL)
    seen: list[str] = []
    real = _scratch._rmdir

    def stopped(name: str, dir_fd: int) -> None:
        if name == reclaim_name:
            done = subprocess.run(  # noqa: S603 -- static argv: sys.executable and a literal script
                [sys.executable, "-c", _SWEEP_PROBE],
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            seen.append(done.stdout.strip())
        real(name, dir_fd)

    monkeypatch.setattr(_scratch, "_rmdir", stopped)
    assert arena.reclaim().disposition is Disposition.REMOVED
    assert seen == ["1 0"] and _names(temp_root) == []  # the sweep saw `live`, removed nothing


# -- AT-E25: a nested publication stage fails the sweep ------------------------------------------


def test_nested_stage_fails_the_sweep(temp_root: Path) -> None:
    outer = plant(temp_root)
    stage = make_stage(outer)
    before = snapshot(stage)
    for _ in range(2):
        _only(sweep_scratch(apply=True), failed=1)
        assert snapshot(stage) == before and (outer / MARKER).is_file()


def test_report_type() -> None:
    assert isinstance(sweep_scratch(apply=True), ReclaimReport)
