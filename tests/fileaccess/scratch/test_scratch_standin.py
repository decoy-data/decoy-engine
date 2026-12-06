"""S2a-1c-iii-a0: the win32 stand-in speaks the scratch capability protocol.

The stand-in (`Win32Scratch`) is built over a protected directory directly, so these cells run on
every host. Only the file creator is host specific (the owner-only descriptor exists on Windows
only), so a POSIX run swaps in a test creator and the Windows lane runs the real one. All values
are made up."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.fileaccess import (
    FileAccessDenied,
    FileAccessUnavailable,
    FileRequest,
    FileRole,
    ProtectedDirUnsafe,
    ScratchArena,
    ScratchDir,
    ScratchScope,
    protected_scratch_dir,
)
from decoy_engine.fileaccess import _protected_dir as protected_dir
from decoy_engine.fileaccess._protected_dir import Win32Scratch
from decoy_engine.fileaccess._scratch_reports import Disposition
from decoy_engine.fileaccess.adapters import arrow
from decoy_engine.profile._readers import LazySource

TABLE = pa.table({"k": [1, 2, 3], "v": ["a", "b", "c"]})


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(root))
    return root


@pytest.fixture(autouse=True)
def owner_only_creator(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Windows lane uses the real creator; elsewhere a plain 0600 create stands in for it."""
    if sys.platform != "win32":
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        monkeypatch.setattr(
            protected_dir, "_create_owner_only", lambda path: os.open(path, flags, 0o600)
        )


@pytest.fixture
def stand_in() -> Iterator[Win32Scratch]:
    with protected_scratch_dir(prefix="decoy-stage-") as root:
        yield Win32Scratch(root, scope=True)


def _write(scratch: ScratchDir, component: str) -> None:
    arrow.write_table(TABLE, scratch, component)


def _plant(path: Path) -> None:
    (path / "sub").mkdir(parents=True)
    (path / "top").write_bytes(b"x")
    (path / "sub" / "leaf").write_bytes(b"y")


def _symlink(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("this host cannot make a symbolic link")


def test_stand_in_and_arena_satisfy_the_protocols(stand_in: Win32Scratch) -> None:
    child = stand_in.create_dir("c")
    assert isinstance(stand_in, ScratchDir) and isinstance(child, ScratchDir)
    assert isinstance(stand_in, ScratchScope)
    assert stand_in.display == "engine.scratch" and stand_in.strict is True
    if sys.platform != "win32":
        with ScratchArena.fresh() as arena:
            assert isinstance(arena, ScratchDir) and isinstance(arena, ScratchScope)
            assert isinstance(arena.create_dir("c"), ScratchDir)


def test_write_through_the_adapter_and_read_back_through_a_relative_source(
    stand_in: Win32Scratch,
) -> None:
    child = stand_in.create_dir("staged")
    _write(child, "k.parquet")
    reader = child.reader()
    released = Path(child.local_path("k.parquet"))
    assert LazySource(Path("k.parquet"), access=reader).to_table() == TABLE
    assert LazySource(released, access=reader).to_table() == TABLE


def test_the_adapter_calls_create_file_once_and_owns_the_descriptor(
    stand_in: Win32Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[str] = []
    real = protected_dir._create_owner_only
    monkeypatch.setattr(protected_dir, "_create_owner_only", lambda p: made.append(p) or real(p))
    _write(stand_in, "once.parquet")
    assert [os.path.basename(p) for p in made] == ["once.parquet"]


@pytest.mark.parametrize("cell", ["dotdot", "separator", "absolute_elsewhere", "dir_request"])
def test_reader_denies(stand_in: Win32Scratch, tmp_path: Path, cell: str) -> None:
    outside = tmp_path / "outside.parquet"
    arrow.write_table(TABLE, stand_in, "in.parquet")
    shutil.copy(stand_in.local_path("in.parquet"), outside)
    reader = stand_in.reader()
    named = {
        "dotdot": Path("../outside.parquet"),
        "separator": Path("sub/in.parquet"),
        "absolute_elsewhere": outside,
        "dir_request": Path("."),
    }[cell]
    with pytest.raises(FileAccessDenied):
        LazySource(named, access=reader).to_table()


@pytest.mark.parametrize("cell", ["file_link", "dir_link"])
def test_reader_denies_a_link_out_of_the_scope(
    stand_in: Win32Scratch, tmp_path: Path, cell: str
) -> None:
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    arrow.write_table(TABLE, stand_in, "in.parquet")
    shutil.copy(stand_in.local_path("in.parquet"), outside / "o.parquet")
    root = Path(stand_in.local_path())
    if cell == "file_link":
        _symlink(outside / "o.parquet", root / "link.parquet")
        named = Path("link.parquet")
    else:
        _symlink(outside, root / "dlink")
        named = Path("dlink") / "o.parquet"
    with pytest.raises(FileAccessDenied):
        LazySource(named, access=stand_in.reader()).to_table()


def test_rename_moves_a_child_and_is_refused_after_reclaim(stand_in: Win32Scratch) -> None:
    _write(stand_in, "a.part")
    stand_in.rename("a.part", "a.parquet")
    assert not Path(stand_in.local_path("a.part")).exists()
    assert Path(stand_in.local_path("a.parquet")).is_file()
    with pytest.raises(FileAccessDenied):
        stand_in.rename("a.parquet", "../out")
    stand_in.reclaim()
    with pytest.raises(FileAccessUnavailable):
        stand_in.rename("a.parquet", "b")


def test_rename_refuses_a_child_swapped_for_a_link(stand_in: Win32Scratch, tmp_path: Path) -> None:
    child = stand_in.create_dir("kid")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "victim").write_text("keep")
    shutil.rmtree(stand_in.local_path("kid"))
    _symlink(outside, Path(stand_in.local_path("kid")))
    _write(stand_in, "a.part")
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        stand_in.rename("a.part", "kid")
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        stand_in.rename("kid", "b")
    assert (outside / "victim").read_text() == "keep"
    assert child is not None


def test_a_child_refuses_every_write_once_it_is_swapped_for_a_link(
    stand_in: Win32Scratch, tmp_path: Path
) -> None:
    child = stand_in.create_dir("kid")
    outside = tmp_path / "outside"
    (outside / "x").mkdir(parents=True)
    (outside / "a").write_text("src")
    (outside / "b").write_text("dst")
    (outside / "x" / "keep").write_text("keep")
    shutil.rmtree(stand_in.local_path("kid"))
    _symlink(outside, Path(stand_in.local_path("kid")))
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        child.rename("a", "b")
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        child.create_file("new")
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        child.remove_tree("x")
    assert (outside / "a").read_text() == "src"
    assert (outside / "b").read_text() == "dst"
    assert not (outside / "new").exists()
    assert (outside / "x" / "keep").exists()


def test_a_stand_in_refuses_writes_when_its_issued_root_is_a_link(
    stand_in: Win32Scratch, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a").write_text("src")
    (outside / "b").write_text("dst")
    top = Path(stand_in.local_path())
    shutil.rmtree(top)
    _symlink(outside, top)
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        stand_in.rename("a", "b")
    with pytest.raises(protected_dir.ProtectedDirUnsafe):
        stand_in.create_file("new")
    assert (outside / "a").read_text() == "src"
    assert (outside / "b").read_text() == "dst"
    assert not (outside / "new").exists()


def test_reader_is_refused_after_reclaim(stand_in: Win32Scratch) -> None:
    _write(stand_in, "k.parquet")
    reader = stand_in.reader()
    assert stand_in.reclaim().disposition is Disposition.REMOVED
    with pytest.raises(FileAccessDenied):
        LazySource(Path("k.parquet"), access=reader).to_table()
    with pytest.raises(FileAccessUnavailable):
        stand_in.reader()
    with pytest.raises(FileAccessUnavailable):
        stand_in.create_file("again")


@pytest.mark.parametrize(
    "case", ["nested", "symlinked_child", "file_child", "bad_component", "unremovable"]
)
def test_remove_tree_reports(
    case: str, stand_in: Win32Scratch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(stand_in.local_path())
    if case == "nested":
        _plant(root / "t")
        assert stand_in.remove_tree("t").disposition is Disposition.REMOVED
        assert not (root / "t").exists()
    elif case == "symlinked_child":
        target = tmp_path / "target"
        target.mkdir()
        (target / "keep").write_text("x")
        _symlink(target, root / "t")
        assert stand_in.remove_tree("t").disposition is Disposition.RETAINED
        assert (target / "keep").read_text() == "x"  # the link is never followed
    elif case == "file_child":
        (root / "t").write_bytes(b"x")
        assert stand_in.remove_tree("t").disposition is Disposition.RETAINED
    elif case == "bad_component":
        _plant(root / "t")
        for bad in ("t/sub", "t\\sub", "..", "", "C:t"):
            with pytest.raises(FileAccessDenied):
                stand_in.remove_tree(bad)
        assert (root / "t" / "sub" / "leaf").is_file()
    else:
        _plant(root / "t")
        with _removal_fails(monkeypatch):
            report = stand_in.remove_tree("t")
        assert report.disposition is Disposition.RETAINED
        assert report.retained_bytes is None and report.retained_inodes is None
        assert (root / "t" / "top").is_file()


@contextmanager
def _removal_fails(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Make every file removal fail, on any host and for any user (a read-only directory does not
    stop a privileged one). Scoped, so the fixture's own cleanup still removes the tree."""

    def refuse(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "denied")

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "unlink", refuse)
        scoped.setattr(os, "remove", refuse)
        yield


def test_reclaim_is_idempotent_and_only_the_opener_reclaims(stand_in: Win32Scratch) -> None:
    root = Path(stand_in.local_path())
    child = stand_in.create_dir("c")
    _write(child, "k.parquet")
    with pytest.raises(FileAccessUnavailable):
        child.reclaim()
    first = stand_in.reclaim()
    assert first.disposition is Disposition.REMOVED
    assert stand_in.reclaim() is first
    assert not root.exists()


def test_reclaim_reports_a_retained_tree(
    stand_in: Win32Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(stand_in, "k.parquet")
    with _removal_fails(monkeypatch):
        report = stand_in.reclaim()
    assert report.disposition is Disposition.RETAINED
    assert report.retained_bytes is None and report.retained_inodes is None
    assert stand_in.reclaim() is report


def test_create_file_refuses_a_path_and_a_link(stand_in: Win32Scratch, tmp_path: Path) -> None:
    for bad in ("a/b", "..", "", "a\\b"):
        with pytest.raises(FileAccessDenied):
            stand_in.create_file(bad)
    _symlink(tmp_path, Path(stand_in.local_path()) / "dlink")
    with pytest.raises(ProtectedDirUnsafe):
        stand_in.create_file("dlink")
    with pytest.raises(ProtectedDirUnsafe):
        stand_in.create_dir("dlink")


@pytest.mark.skipif(sys.platform == "win32", reason="the real creator is the Windows lane's")
def test_the_creator_refuses_off_windows(
    stand_in: Win32Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()
    with pytest.raises(FileAccessUnavailable):
        stand_in.create_file("f")


ALIASES = ["spill.", "spill ", "NUL", "con.txt", "COM1", "a:b", "a*b", "a|b", "", "a\\b"]
# Outside the allowed grammar, so refused without a list of what Windows reads them as.
ALIASES += [
    "LPT\u00b2.txt",
    "COM\u00b9",
    "CONIN$",
    "CONOUT$",
    "a b",
    ".a",
    "a..b",
    "\u00e9",
    "a" * 256,
]
# Every name the engine gives the stand-in today, and the staged-file shape.
ENGINE_NAMES = ["keys", "columns", "subset", "tee-0001", "s0001.orders.parquet", "COM0", "a_b-c.d"]
ENGINE_NAMES.append("hold-0123456789abcdef0123456789abcdef")


def test_remove_tree_without_a_name_keeps_every_sibling(stand_in: Win32Scratch) -> None:
    root = Path(stand_in.local_path())
    _plant(root / "one")
    _plant(root / "two")
    for bad in (None, ""):
        with pytest.raises((FileAccessDenied, TypeError)):
            stand_in.remove_tree(bad)  # type: ignore[arg-type]
    assert (root / "one" / "top").is_file() and (root / "two" / "sub" / "leaf").is_file()


@pytest.mark.parametrize("alias", ALIASES)
def test_windows_aliases_are_refused_everywhere(stand_in: Win32Scratch, alias: str) -> None:
    """`spill.` and `spill ` name `spill` on Windows; device names and stream names are not files."""
    root = Path(stand_in.local_path())
    _plant(root / "spill")
    calls = [
        lambda: stand_in.create_dir(alias),
        lambda: stand_in.create_file(alias),
        lambda: stand_in.local_path(alias),
        lambda: stand_in.remove_tree(alias),
        lambda: LazySource(Path(alias), access=stand_in.reader()).to_table(),
    ]
    for call in calls:
        with pytest.raises(FileAccessDenied):
            call()
    assert (root / "spill" / "top").is_file()


@pytest.mark.parametrize("name", ENGINE_NAMES)
def test_engine_names_are_allowed(stand_in: Win32Scratch, name: str) -> None:
    assert Path(stand_in.create_dir(name).local_path()).is_dir()
    assert stand_in.remove_tree(name).disposition is Disposition.REMOVED


def test_a_handle_issued_before_reclaim_refuses_a_retained_file(
    stand_in: Win32Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(stand_in, "k.parquet")
    request = FileRequest(FileRole.SOURCE, "read", "k.parquet", "engine.scratch")
    handle = stand_in.reader().open_read(request)
    assert handle.read_all(4) == b"PAR1"
    with _removal_fails(monkeypatch):
        assert stand_in.reclaim().disposition is Disposition.RETAINED
    assert (stand_in._root / "k.parquet").is_file()  # the file the handle named survives
    for use in (
        handle.read_all,
        handle.open_binary,
        handle.open_text,
        handle.library_path,
        handle.stat,
        handle.identity,
        handle.fileno,
    ):
        with pytest.raises(FileAccessDenied):
            use()
    handle.close()


def test_a_retained_tree_refuses_every_earlier_handle(
    stand_in: Win32Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    child = stand_in.create_dir("c")
    _write(child, "k.parquet")
    reader = child.reader()
    with _removal_fails(monkeypatch):
        assert stand_in.reclaim().disposition is Disposition.RETAINED
    with pytest.raises(FileAccessDenied):
        LazySource(Path("k.parquet"), access=reader).to_table()
    for use in (
        lambda: child.create_file("again"),
        lambda: child.create_dir("d"),
        lambda: child.local_path("k.parquet"),
        lambda: child.remove_tree("x"),
        child.reader,
    ):
        with pytest.raises(FileAccessUnavailable):
            use()
