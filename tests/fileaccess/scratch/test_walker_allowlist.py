"""F26 E3a-1: the descriptor walk empties only what it may (plan 74 revision 10, G6).

`_rmtree_fd` empties a directory when it is the caller's own root, a plain directory, or an arena
`_judge_arena` finds dead or empty. Every other engine-named directory (a live or pending arena,
an arena name with no proof, any publication stage) is retained, whatever its lock says.
Cells: AT-E21 (nested arenas), AT-E23 (the arena lock is taken before its name exists), AT-E25
(nested publication stages). A child is a real process, so a live arena is really locked and a
dead one is really killed.
"""

from __future__ import annotations

import errno
import fcntl
import os
import secrets
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType
from typing import Any

import pytest

from decoy_engine.fileaccess import ScratchArena
from decoy_engine.fileaccess._scratch_reports import CleanupReport, Disposition
from tests.fileaccess.publication._chain_support import (
    UNIT_BYTES,
    UNIT_FILE,
    output_dir,
    stage_unit,
)
from tests.fileaccess.publication._reclaim_support import LiveWriter, snapshot
from tests.fileaccess.publication.test_stage_liveness import _exclusive_free, _force_flock
from tests.fileaccess.support import fd_path

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX liveness lock"),
    pytest.mark.serial,
]
REPO = Path(__file__).resolve().parents[3]
FINAL, RECLAIM, PENDING = "decoy-arena-v1-", "._decoy_arena_reclaim_", "decoy-arena-pending-"
MARKER = ".decoy-arena"
STAGE_MARKER = ".decoy-publication-stage"

_PEER = """
import os, sys
from decoy_engine.fileaccess import ScratchArena
arena = ScratchArena.fresh(under=sys.argv[1])
fd = arena.create_file("f")
os.write(fd, b"inner")
os.close(fd)
print(os.path.basename(arena.local_path()), flush=True)
for line in sys.stdin:
    fd = arena.create_file("g")
    os.write(fd, b"more")
    os.close(fd)
    print(os.path.getsize(arena.local_path("g")), flush=True)
"""
_HOLDER = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY)
fcntl.flock(fd, fcntl.LOCK_SH)
print("held", flush=True)
sys.stdin.readline()
"""


class Child:
    """A child process at a barrier. `kill()` ends it, so whatever it owns is dead and unlocked."""

    def __init__(self, script: str, arg: str, *more: str) -> None:
        self.proc = subprocess.Popen(  # noqa: S603 -- static argv: sys.executable and a literal script
            [sys.executable, "-c", script, arg, *more],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            cwd=REPO,
        )
        assert self.proc.stdout is not None
        self.first = self.proc.stdout.readline().strip()
        assert self.first, "the child did not reach its barrier"

    def ask(self) -> str:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write("go\n")
        self.proc.stdin.flush()
        return self.proc.stdout.readline().strip()

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(60)

    def __enter__(self) -> Child:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.kill()


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def outer() -> Iterator[ScratchArena]:
    with ScratchArena.fresh() as made:
        yield made


def _plant(parent: Path, name: str, *, marker: str | None) -> Path:
    """A 0700 directory holding one file and, with `marker`, a 0600 arena marker for that token."""
    path = parent / name
    path.mkdir()
    (path / "a").write_bytes(b"data-a")
    if marker is not None:
        (path / MARKER).write_bytes(b"decoy-arena-v1:" + marker.encode() + b"\n")
        os.chmod(path / MARKER, 0o600)
    os.chmod(path, 0o700)
    return path


def _remove(outer: ScratchArena, plain: ScratchArena, route: str, name: str) -> CleanupReport:
    """`owner`: the outer arena's reclaim. `target`: `name` is the walker root, with no proof.
    `parent`: the walk reaches `name` below the plain directory `p`."""
    if route == "owner":
        return outer.reclaim()
    return plain.remove_tree(name) if route == "target" else outer.remove_tree("p")


def _dead_arena(parent: Path) -> Path:
    """A real arena made by a child inside `parent`, then killed: final name, marker, free lock."""
    with Child(_PEER, str(parent)) as peer:
        return parent / peer.first


# -- AT-E21: nested arenas ----------------------------------------------------------------------


def test_live_nested_arena_survives_owner_reclaim(outer: ScratchArena) -> None:
    root = Path(outer.local_path())
    with Child(_PEER, str(root)) as peer:
        inner = root / peer.first
        before = snapshot(inner)
        assert outer.reclaim().disposition is Disposition.RETAINED
        assert snapshot(inner) == before and (inner / "f").read_bytes() == b"inner"
        assert peer.ask() == "4"  # the inner owner still creates files and reads them by path
    assert (root / MARKER).is_file()  # the outer is left under its final name, provable


@pytest.mark.parametrize("route", ["target", "parent"])
@pytest.mark.parametrize(
    "kind", ["live_arena", "pending_arena", "name_only", "marker_only", "token_mismatch"]
)
def test_reserved_directory_is_retained(outer: ScratchArena, kind: str, route: str) -> None:
    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    peer = Child(_PEER, str(where)) if kind == "live_arena" else None
    try:
        if peer is not None:
            made = where / peer.first
        elif kind == "pending_arena":
            made = _plant(where, PENDING + secrets.token_hex(8), marker=secrets.token_hex(8))
        elif kind == "name_only":
            made = _plant(where, FINAL + secrets.token_hex(8), marker=None)
        elif kind == "marker_only":
            made = _plant(where, "plain-dir", marker=secrets.token_hex(8))
        else:
            made = _plant(where, FINAL + secrets.token_hex(8), marker=secrets.token_hex(8))
        before = snapshot(made)
        assert _remove(outer, plain, route, made.name).disposition is Disposition.RETAINED
        assert snapshot(made) == before
        if peer is not None:
            assert peer.ask() == "4"
    finally:
        if peer is not None:
            peer.kill()


@pytest.mark.parametrize("route", ["target", "parent"])
def test_dead_nested_arena_is_removed(outer: ScratchArena, route: str) -> None:
    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    dead = _dead_arena(where)
    assert _remove(outer, plain, route, dead.name).disposition is Disposition.REMOVED
    assert not dead.exists() and (route == "target") == where.exists()


class _Listing:
    def __init__(self, entries: list[os.DirEntry[str]]) -> None:
        self.entries = entries

    def __enter__(self) -> Iterator[os.DirEntry[str]]:
        return iter(self.entries)

    def __exit__(self, *_exc: object) -> None:
        return None


def test_nested_marker_goes_last(outer: ScratchArena, monkeypatch: pytest.MonkeyPatch) -> None:
    """The raw listing ends with the marker, so a walk that did not reorder it pops it first."""
    plain = outer.create_dir("p")
    dead = _dead_arena(Path(outer.local_path()) / "p")
    (dead / "b").write_bytes(b"b")
    real_scandir, real_unlink = os.scandir, os.unlink

    def scandir(fd: Any) -> _Listing:
        with real_scandir(fd) as found:
            return _Listing(sorted(found, key=lambda e: e.name == MARKER))

    def unlink(name: Any, *, dir_fd: int | None = None) -> None:
        if name == "f":  # the last file the walk reaches before the marker
            raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
        real_unlink(name, dir_fd=dir_fd)

    monkeypatch.setattr(os, "scandir", scandir)
    monkeypatch.setattr(os, "unlink", unlink)
    assert plain.remove_tree(dead.name).disposition is Disposition.RETAINED
    monkeypatch.undo()
    assert (dead / MARKER).is_file() and (dead / "f").is_file()


@pytest.mark.parametrize("held", ["free", "held"])
@pytest.mark.parametrize("prefix", [FINAL, RECLAIM])
def test_empty_arena_named_directory(outer: ScratchArena, prefix: str, held: str) -> None:
    outer.create_dir("p")
    empty = Path(outer.local_path()) / "p" / (prefix + secrets.token_hex(8))
    empty.mkdir(mode=0o700)
    if held == "free":
        assert outer.remove_tree("p").disposition is Disposition.REMOVED
        assert not empty.exists()
        return
    with Child(_HOLDER, str(empty)):
        assert outer.remove_tree("p").disposition is Disposition.RETAINED
        assert empty.is_dir()


# -- AT-E23: the arena lock is taken before its final name exists -------------------------------


@pytest.mark.parametrize("code", ["ENOLCK", "ENOTSUP", "EIO"])
def test_arena_lock_failure_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    real, calls = fcntl.flock, []
    number = getattr(errno, code)

    def flock(fd: int, operation: int) -> None:
        if os.path.basename(fd_path(fd)).startswith(PENDING):
            calls.append(operation)
            raise OSError(number, os.strerror(number))
        real(fd, operation)

    monkeypatch.setattr(fcntl, "flock", flock)
    base = tmp_path / "under"
    base.mkdir()
    with pytest.raises(OSError):
        ScratchArena.fresh(under=base)
    assert calls == [fcntl.LOCK_SH]  # non-vacuity: the arena lock was the call that failed
    assert list(base.iterdir()) == []  # no final name and no pending name


# -- AT-E25: a nested publication stage is never descended --------------------------------------


def _stage_tree(stage: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(stage)): p.read_bytes() for p in sorted(stage.rglob("*")) if p.is_file()
    }


@pytest.mark.parametrize("route", ["owner", "target", "parent"])
@pytest.mark.parametrize("life", ["locked", "unlocked", "dead"])
def test_nested_stage_is_never_descended(
    outer: ScratchArena, monkeypatch: pytest.MonkeyPatch, life: str, route: str
) -> None:
    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    txn: Any = None
    if life == "dead":
        writer = LiveWriter(where / "out")
        writer.proc.kill()
        writer.proc.wait(60)
        stage = writer.stage
    else:
        if life == "unlocked":
            _force_flock(monkeypatch, [OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))])
        handle, _ = output_dir("ambient", where, "out")
        txn = handle.begin("dir", "exclusive", label="publication")
        stage_unit(txn)
        (stage,) = [p for p in where.iterdir() if p.name.startswith("._decoy_publication_pending_")]
        if life == "unlocked":
            assert _exclusive_free(stage)  # non-vacuity: a live stage whose lock is free
    before = _stage_tree(stage)
    assert before
    assert _remove(outer, plain, route, stage.name).disposition is Disposition.RETAINED
    assert _stage_tree(stage) == before and (stage / STAGE_MARKER).is_file()
    if txn is not None:
        txn.publish()
        assert (where / "out" / UNIT_FILE).read_bytes() == UNIT_BYTES


def test_published_unit_inside_arena_is_removed(outer: ScratchArena) -> None:
    outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    handle, _ = output_dir("ambient", where, "out")
    txn = handle.begin("dir", "exclusive", label="publication")
    stage_unit(txn)
    txn.publish()
    assert (where / "out" / STAGE_MARKER).is_file()  # the unit keeps its marker as metadata
    assert outer.reclaim().disposition is Disposition.REMOVED
    assert not where.exists()


# -- case-insensitive volumes: another spelling of a reserved name is the same directory --------


@pytest.mark.parametrize("route", ["target", "parent"])
@pytest.mark.parametrize("kind", ["stage", "arena"])
def test_upper_case_reserved_name_is_retained(outer: ScratchArena, kind: str, route: str) -> None:
    """On Linux the upper-case name is its own directory; on a case-insensitive volume it is the
    live one. No marker is planted, so only the name can reserve it: the stored-name rule keeps the walker from emptying it."""
    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    prefix = "._DECOY_PUBLICATION_PENDING_" if kind == "stage" else "DECOY-ARENA-V1-"
    made = _plant(where, prefix + secrets.token_hex(8), marker=None)
    before = snapshot(made)
    assert _remove(outer, plain, route, made.name).disposition is Disposition.RETAINED
    assert snapshot(made) == before


@pytest.mark.parametrize("kind", ["stage", "arena"])
def test_upper_case_spelling_of_a_live_directory(outer: ScratchArena, kind: str) -> None:
    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    peer: Child | None = None
    if kind == "arena":
        peer = Child(_PEER, str(where))
        live = where / peer.first
    else:
        writer = LiveWriter(where / "out")
        live = writer.stage
    try:
        spelled = live.parent / live.name.upper()
        if not spelled.exists() or not os.path.samefile(spelled, live):
            pytest.skip("a case-sensitive volume: the upper-case name is another directory")
        before = snapshot(live)
        assert plain.remove_tree(live.name.upper()).disposition is Disposition.RETAINED
        assert snapshot(live) == before
    finally:
        if peer is not None:
            peer.kill()
        else:
            writer.finish("abort")


# -- the caller's spelling does not count: the stored name is classified ------------------------


def _walk_as(parent: Path, stored: str, spelled: str) -> None:
    """Open the directory `stored` and hand the walker `spelled`, as a volume that ignores case or
    a zero-width character would when it resolves the caller's name to the stored directory."""
    from decoy_engine.fileaccess._fdtree import _rmtree_fd

    parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fd = os.open(stored, os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent_fd)
        try:
            _rmtree_fd(fd, parent_fd, None, name=spelled)
        finally:
            os.close(fd)
    finally:
        os.close(parent_fd)


@pytest.mark.parametrize("spelling", ["upper", "zero_width"])
@pytest.mark.parametrize("prefix", ["._decoy_publication_pending_", FINAL])
def test_caller_spelling_is_not_classified(outer: ScratchArena, prefix: str, spelling: str) -> None:
    where = Path(outer.local_path())
    stored = prefix + secrets.token_hex(8)
    made = _plant(where, stored, marker=None)
    before = snapshot(made)
    spelled = stored.upper() if spelling == "upper" else prefix[:3] + "\u200c" + stored[3:]
    with pytest.raises(OSError) as raised:
        _walk_as(where, stored, spelled)
    assert raised.value.errno == errno.EBUSY
    assert snapshot(made) == before


@pytest.mark.parametrize("how", ["moved_away", "removed"])
def test_a_held_directory_with_no_entry_is_retained(outer: ScratchArena, how: str) -> None:
    where = Path(outer.local_path())
    made = _plant(where, "gone-soon", marker=None)
    parent_fd = os.open(where, os.O_RDONLY | os.O_DIRECTORY)
    fd = os.open("gone-soon", os.O_RDONLY | os.O_DIRECTORY, dir_fd=parent_fd)
    try:
        elsewhere = where / "elsewhere"
        elsewhere.mkdir()
        if how == "moved_away":
            os.rename(made, elsewhere / "moved")
            kept = elsewhere / "moved"
        else:
            (made / "a").unlink()
            os.rmdir(made)
            kept = None
        from decoy_engine.fileaccess._fdtree import _rmtree_fd

        with pytest.raises(OSError) as raised:
            _rmtree_fd(fd, parent_fd, None, name="gone-soon")
        # A removed directory fails earlier, in the mount lookup (ENOENT); both leave it alone.
        assert raised.value.errno == (errno.EBUSY if kept else errno.ENOENT)
        assert kept is None or (kept / "a").read_bytes() == b"data-a"
    finally:
        os.close(fd)
        os.close(parent_fd)


@pytest.mark.parametrize("route", ["target", "parent"])
@pytest.mark.parametrize("label", ["delivery_slots", "pointer", "hold", "table_sink", "vault"])
def test_every_stage_label_is_retained(outer: ScratchArena, label: str, route: str) -> None:
    """A live stage of any label under a plain directory of an arena is never emptied. Its name
    carries the label's prefix; it has no marker, so only the reserved list can keep it."""
    from decoy_engine.fileaccess._output import STAGE_PREFIX

    plain = outer.create_dir("p")
    where = Path(outer.local_path()) / "p"
    made = _plant(where, STAGE_PREFIX[label] + secrets.token_hex(6), marker=None)
    before = snapshot(made)
    assert _remove(outer, plain, route, made.name).disposition is Disposition.RETAINED
    assert snapshot(made) == before
