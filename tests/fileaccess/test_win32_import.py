"""F26 AT-E14 (E1 cell): the descriptor leaf imports and runs where `fcntl` does not exist.

Plan `docs/plans/2026-11-16-f26-v1-rescope.md` 3.1 "Module layout" and 6.1 AT-E14. The leaf
is loaded a second time, from its file, in a fresh interpreter whose `fcntl` import fails, and it
must come up with no lock bound. The `test_win32_noop` cells for the reclaim functions join with
E2a and E3.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_CHILD = """
import importlib.util, os, sys
sys.path[:0] = {paths!r}
import decoy_engine.fileaccess._fdtree as shipped
sys.modules["fcntl"] = None  # `import fcntl` now raises ImportError
spec = importlib.util.spec_from_file_location("fdtree_nofcntl", shipped.__file__)
leaf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(leaf)
fd = os.open(".", os.O_RDONLY)
print(leaf.hold_stage_lock(fd), leaf.fcntl is None)
"""


def _import_roots() -> list[str]:
    """Where this run imports decoy_engine from: `-I` drops PYTHONPATH, so the child is told."""
    import decoy_engine

    return [str(Path(decoy_engine.__file__).resolve().parent.parent)]


def test_fileaccess_imports_without_fcntl(tmp_path: Path) -> None:
    done = subprocess.run(  # noqa: S603 -- static argv: sys.executable and a literal script
        [sys.executable, "-I", "-c", _CHILD.format(paths=_import_roots())],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["False", "True"]  # unlocked, and no fcntl bound


def test_win32_noop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-E14 (E2a cell): on win32 the stage reclaim returns an empty report and touches nothing."""
    from decoy_engine.fileaccess import ReclaimReport, _fdtree, reclaim_stages
    from tests.fileaccess.publication._reclaim_support import make_stage, snapshot

    make_stage(tmp_path)
    before = snapshot(tmp_path)
    monkeypatch.setattr(_fdtree, "fcntl", None)
    assert reclaim_stages(tmp_path, apply=False, min_age_s=0) == ReclaimReport()
    assert snapshot(tmp_path) == before


def test_sweep_noop_without_fcntl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-E14a: on win32 the scratch sweep returns an empty report and touches nothing."""
    from decoy_engine.fileaccess import ReclaimReport, _fdtree, sweep_scratch
    from tests.fileaccess.publication._reclaim_support import snapshot
    from tests.fileaccess.scratch._arena_support import plant

    plant(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    before = snapshot(tmp_path)
    monkeypatch.setattr(_fdtree, "fcntl", None)
    assert sweep_scratch(apply=False) == ReclaimReport()
    assert snapshot(tmp_path) == before
