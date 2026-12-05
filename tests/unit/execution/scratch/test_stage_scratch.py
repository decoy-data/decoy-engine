"""G6-2: a pipeline stage opens one scratch arena and hands children to its producers.

The post-scan stage and the subset stage used to make a plain `decoy-post-scan-*` or
`decoy-ooc-run-*` directory per producer, so a killed run left directories the arena sweep could
not prove. Each now enters `fileaccess.stage_scratch()` once. All values are made up."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import fileaccess
from decoy_engine.fileaccess import ScratchArena, _scratch
from decoy_engine.fileaccess._fdtree import ARENA_MAGIC, ARENA_MARKER
from tests.unit.execution._sample_run_support import VAR
from tests.unit.execution.scratch._stage_probe import STAGES, run_stage

ROOT = Path(__file__).resolve().parents[4]
ARENA_NAME = re.compile(r"decoy-arena-v1-[0-9a-f]{16}")


class _Seen:
    def __init__(self) -> None:
        self.arenas = 0
        self.plain = 0
        self.children: list[str] = []


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Seen:
    monkeypatch.setenv(VAR, "ab" * 32)
    monkeypatch.setenv("TMPDIR", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    found = _Seen()
    real_fresh = ScratchArena.fresh.__func__  # type: ignore[attr-defined]
    real_dir = ScratchArena.create_dir
    real_plain = fileaccess.protected_scratch_dir

    def fresh(cls: Any, **kwargs: Any) -> ScratchArena:
        found.arenas += 1
        return real_fresh(cls, **kwargs)

    def create_dir(self: ScratchArena, component: str) -> ScratchArena:
        if not self._rel:
            found.children.append(component)
        return real_dir(self, component)

    def plain(*args: Any, **kwargs: Any) -> Any:
        found.plain += 1
        return real_plain(*args, **kwargs)

    monkeypatch.setattr(ScratchArena, "fresh", classmethod(fresh))
    monkeypatch.setattr(ScratchArena, "create_dir", create_dir)
    monkeypatch.setattr(fileaccess, "protected_scratch_dir", plain)
    return found


EXPECTED_CHILDREN = {
    "post_scan": {"keys", "columns"},
    "post_scan_loader": {"tee", "keys", "columns"},
    "subset": {"subset"},
}


@pytest.mark.parametrize("stage", STAGES)
def test_one_arena_per_stage_entry(stage: str, seen: _Seen, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    run_stage(stage, work)
    assert seen.plain == 0
    # A subset run also has its route's own arena, so the stage's is the one holding `subset`.
    assert seen.arenas == (2 if stage == "subset" else 1)
    assert EXPECTED_CHILDREN[stage] <= {name.rsplit("-", 1)[0] for name in seen.children}
    assert [n for n in seen.children if n.startswith("subset")] == (
        ["subset"] if stage == "subset" else []
    )
    assert os.listdir(tmp_path / "tmp") == []  # the stage closed its arena


@pytest.mark.parametrize("stage", STAGES)
def test_kill_leaves_only_arenas(stage: str, tmp_path: Path) -> None:
    """A stage killed while it holds scratch leaves only directories the sweep can prove."""
    work, private, sentinel = tmp_path / "work", tmp_path / "tmp", tmp_path / "up"
    work.mkdir()
    private.mkdir()
    env = {**os.environ, "TMPDIR": str(private), "PYTHONPATH": f"{ROOT}:{ROOT / 'src'}"}
    child = subprocess.Popen(  # noqa: S603 - our own interpreter and module, test-made arguments
        [
            sys.executable,
            "-m",
            "tests.unit.execution.scratch._stage_kill_child",
            stage,
            str(work),
            str(sentinel),
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(600):
            if sentinel.exists() or child.poll() is not None:
                break
            time.sleep(0.1)
        assert sentinel.exists(), child.stderr.read().decode() if child.stderr else "no sentinel"
    finally:
        child.kill()
        child.wait()
        if child.stderr:
            child.stderr.close()
    left = sorted(p.name for p in private.iterdir())
    assert left, "the killed stage left no scratch at all"
    for name in left:
        assert ARENA_NAME.fullmatch(name), f"{name}: not an arena"
        marker = private / name / ARENA_MARKER
        assert marker.read_bytes().startswith(ARENA_MAGIC), f"{name}: no valid marker"


@pytest.mark.parametrize("stage", STAGES)
def test_stage_without_an_arena_host_refuses_typed_and_leaves_nothing(
    stage: str, seen: _Seen, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """On a host with no arena (win32) every stage here refuses as the arena did on main: its
    producers reach arena operations (a key stager, a scratch reader, a DuckDB spill adopt) the
    stand-in lacks."""
    monkeypatch.setattr(_scratch, "_arena_supported", lambda: False)
    work = tmp_path / "work"
    work.mkdir()
    with pytest.raises(fileaccess.FileAccessUnavailable):
        run_stage(stage, work)
    assert seen.arenas == 0
    assert os.listdir(tmp_path / "tmp") == []


def test_the_default_entry_refuses_without_an_arena_host(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(_scratch, "_arena_supported", lambda: False)
    with pytest.raises(fileaccess.FileAccessUnavailable):
        with fileaccess.stage_scratch():
            raise AssertionError("yielded")
    assert os.listdir(tmp_path) == []


def test_fallback_child_is_owner_only_under_scratch_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(_scratch, "_arena_supported", lambda: False)
    with fileaccess.stage_scratch(win32_stand_in=True) as stage:
        first = stage.create_dir("a")
        child, nested = Path(first.local_path()), Path(first.create_dir("b").local_path())
        assert child.parent.parent == fileaccess.scratch_root()
        assert nested.parent == child
        assert child.stat().st_mode & 0o777 == 0o700 == nested.stat().st_mode & 0o777
    assert not child.exists()


@pytest.mark.parametrize("name", ["a\\b", "C:x", "C:\\x", "..", "/x", "x:y", ".", ""])
def test_fallback_refuses_any_name_that_is_not_one_plain_component(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    monkeypatch.setattr(_scratch, "_arena_supported", lambda: False)
    with fileaccess.stage_scratch(win32_stand_in=True) as stage:
        with pytest.raises(fileaccess.FileAccessDenied):
            stage.create_dir(name)
        with pytest.raises(fileaccess.FileAccessDenied):
            stage.local_path(name)
