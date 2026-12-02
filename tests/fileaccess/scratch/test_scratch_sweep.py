"""F26 E3b-1: `sweep_scratch(apply=False)` judges every arena in the scratch root and changes
nothing (plan 74 revision 11, section 3.1).

Cells: AT-E12 (preview changes nothing, a live arena is never renamed, a foreign arena is never
opened), AT-E5a (a linked arena name is unproven), AT-E9a (value-free report, scope cells),
AT-E10a (a lock failure is `lock_unavailable`), AT-E16 (a reclaim name with a bad marker is kept).
"""

from __future__ import annotations

import errno
import fcntl
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.fileaccess import ReclaimReport, ScratchArena, _fdtree, _reclaim, sweep_scratch
from decoy_engine.fileaccess._protected_dir import ScratchRootUnusable
from tests.fileaccess.publication._reclaim_support import snapshot
from tests.fileaccess.scratch._arena_support import FINAL, MAGIC, RECLAIM, plant

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX liveness lock"),
    pytest.mark.serial,
]


@pytest.fixture(autouse=True)
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None) -> Path:
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


def _frozen(root: Path) -> dict[str, tuple[int, ...]]:
    """The tree below `root` plus the root's inode and mode: the root's own mtime and ctime are
    left out because the `scratch_root()` probe makes and removes a directory in it."""
    snap: dict[str, tuple[int, ...]] = dict(snapshot(root))
    ino, mode, *_ = snap["."]
    snap["."] = (ino, mode)
    return snap


def _only(report: ReclaimReport, **expected: int) -> None:
    assert report == ReclaimReport(**expected)


# -- AT-E12: the preview changes nothing ---------------------------------------------------------


def test_preview_changes_nothing(temp_root: Path) -> None:
    plant(temp_root)
    plant(temp_root, RECLAIM)
    plant(temp_root, FINAL, "missing")  # a name without proof and something inside
    (temp_root / "unrelated").write_bytes(b"user file")
    with ScratchArena.fresh(under=temp_root):
        before = _frozen(temp_root)
        report = sweep_scratch(apply=False)
        assert _frozen(temp_root) == before
    _only(report, eligible=2, kept=1, live=1)


def test_live_arena_is_never_renamed(temp_root: Path) -> None:
    with ScratchArena.fresh(under=temp_root) as arena:
        name = os.path.basename(arena.local_path())
        _only(sweep_scratch(apply=False), live=1)
        assert [p.name for p in temp_root.iterdir()] == [name]


@pytest.mark.skipif(os.geteuid() != 0, reason="needs root to own a directory as another uid")
def test_foreign_arena_not_opened(temp_root: Path) -> None:
    path = plant(temp_root)
    os.chown(path, 65534, 65534)
    before = _frozen(temp_root)
    _only(sweep_scratch(apply=False), foreign=1)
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

    monkeypatch.setattr(os, "open", recording)
    _only(sweep_scratch(apply=False), foreign=1)
    assert opened == []


# -- AT-E5a: a link with an arena name is never followed -----------------------------------------


def test_arena_named_symlink_is_unproven(temp_root: Path, tmp_path: Path) -> None:
    target = plant(tmp_path)
    (temp_root / (FINAL + "0123456789abcdef")).symlink_to(target)
    before = snapshot(target)
    _only(sweep_scratch(apply=False), unproven=1)
    assert snapshot(target) == before


# -- AT-E16: a reclaim name is never proof by itself ---------------------------------------------


@pytest.mark.parametrize("defect", ["wrong_magic", "wrong_token", "symlink", "wrong_mode"])
def test_user_reclaim_name_with_invalid_proof_is_kept(temp_root: Path, defect: str) -> None:
    plant(temp_root, RECLAIM, defect)
    before = _frozen(temp_root)
    _only(sweep_scratch(apply=False), kept=1)
    assert _frozen(temp_root) == before


# -- AT-E10a: a lock that cannot be taken is not liveness ----------------------------------------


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
    _only(sweep_scratch(apply=False), lock_unavailable=2)
    assert _frozen(temp_root) == before


# -- AT-E9a: the report holds counts only, and the scope cells -----------------------------------


def _value_free(report: ReclaimReport, *secrets_: str) -> None:
    text = str(report) + repr(report)
    for secret in secrets_:
        assert secret not in text
    assert "decoy-arena" not in text and "_decoy_arena" not in text
    assert all(type(getattr(report, f)) is int for f in report.__dataclass_fields__)
    assert report.young == 0


def test_sweep_report_value_free(temp_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dead = plant(temp_root)
    plant(temp_root, FINAL, "missing")
    (temp_root / (FINAL + "0123456789abcdef")).symlink_to(dead)
    mine = plant(temp_root)
    real_owned = _fdtree._owned
    mine_ino = os.stat(mine).st_ino
    monkeypatch.setattr(
        _reclaim, "_owned", lambda found: found.st_ino != mine_ino and real_owned(found)
    )
    with ScratchArena.fresh(under=temp_root) as arena:
        report = sweep_scratch(apply=False)
        token = os.path.basename(arena.local_path()).removeprefix(FINAL)
    _only(report, eligible=1, kept=1, unproven=1, foreign=1, live=1)
    _value_free(report, token, str(temp_root))


def test_linked_temp_root_is_swept(
    tmp_path: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant(temp_root)
    link = tmp_path / "link"
    link.symlink_to(temp_root)
    monkeypatch.setenv("TMPDIR", str(link))
    _only(sweep_scratch(apply=False), eligible=1)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any directory")
def test_unlistable_root_is_scope_unavailable(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    box = temp_root / "box"
    box.mkdir()
    os.chmod(box, 0o300)  # takes the probe, cannot be listed
    monkeypatch.setenv("TMPDIR", str(box))
    try:
        report = sweep_scratch(apply=False)
    finally:
        os.chmod(box, 0o700)
    _only(report, scope_unavailable=1)
    _value_free(report, str(box))


def test_file_as_temp_root_raises_without_a_cause(
    temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    afile = temp_root / "afile"
    afile.write_bytes(b"x")
    monkeypatch.setenv("TMPDIR", str(afile))
    with pytest.raises(ScratchRootUnusable) as seen:
        sweep_scratch(apply=False)
    assert "TMPDIR" in str(seen.value) and str(afile) not in str(seen.value)
    assert seen.value.__cause__ is None and seen.value.__context__ is None


def test_failed_temp_discovery_is_scope_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(tempfile, "_candidate_tempdir_list", lambda: ["/dev/null/scratch"])
    report = sweep_scratch(apply=False)
    _only(report, scope_unavailable=1)
    _value_free(report, "/dev/null")


def test_relative_temp_variable_with_no_cwd_raises_unusable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TMPDIR", "relative-dir")

    def gone() -> str:
        raise FileNotFoundError(2, "No such file or directory", "/secret/cwd")

    monkeypatch.setattr(os, "getcwd", gone)
    with pytest.raises(ScratchRootUnusable) as seen:
        sweep_scratch(apply=False)
    assert "TMPDIR" in str(seen.value) and "/secret" not in str(seen.value)
    assert seen.value.__cause__ is None and seen.value.__context__ is None


def test_apply_is_not_built() -> None:
    with pytest.raises(NotImplementedError):
        sweep_scratch(apply=True)


def test_support_magic_matches_the_engine() -> None:
    assert MAGIC == _fdtree.ARENA_MAGIC
