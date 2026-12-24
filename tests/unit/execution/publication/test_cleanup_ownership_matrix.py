"""One cleanup owner for the isolated driver: a per-run job directory, no residue on any fault.

D-LAYOUT: a caller `staging_dir` receives one private `decoy-isolated-run-*` directory per run.
The payload, the source copies and `staging_output/` live inside it, and the run's ledger removes
it on every exit. A caller root therefore ends as it began, whatever fault hit the run, and a
retry in the same root never meets an earlier run's files.

Each cell injects one fault into the real call, with the fake child and real staging, and checks
the same oracle: the verdict, no residue, pre-existing paths kept, and a same-root retry that
completes.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import fileaccess
from decoy_engine.execution import _isolated_commit, _isolated_run, run_pipeline_isolated
from decoy_engine.fileaccess import _fdtree
from decoy_engine.publication import PublicationRequest
from tests.unit.execution.publication._isolated_support import ENGINE_VERSION, sources
from tests.unit.execution.publication.test_isolated_commit_memory import CANARY, a_run
from tests.unit.execution.publication.test_isolated_readback_cap import (
    HUGE,
    Run,
    ints,
    scratch,  # noqa: F401  (fixture)
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX isolated route")

JOB = "decoy-isolated-run-"
STAGE = "._decoy_publication_pending_"


def snapshot(root: Path) -> dict[str, tuple[Any, ...]]:
    """Name to (inode, mode, bytes or link target) for each direct entry of `root`."""
    found: dict[str, tuple[Any, ...]] = {}
    for entry in sorted(root.iterdir()):
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode):
            body: Any = os.readlink(entry)
        elif stat.S_ISREG(info.st_mode):
            body = entry.read_bytes()
        else:
            body = sorted(p.name for p in entry.iterdir())
        found[entry.name] = (info.st_ino, stat.S_IMODE(info.st_mode), body)
    return found


def populated(root: Path) -> None:
    """What a caller may keep in its staging root: the names the old layout wrote and refused."""
    root.mkdir(mode=0o700, exist_ok=True)
    (root / "keep-0600").write_bytes(b"a")
    (root / "keep-0600").chmod(0o600)
    (root / "keep-0644").write_bytes(b"b")
    (root / "keep-0644").chmod(0o644)
    (root / "staging_output").mkdir(mode=0o700)
    (root / "staging_output" / "keep.txt").write_bytes(b"c")
    (root / "s0000.parquet").write_bytes(b"d")
    (root / "payload.json").write_bytes(b"{}")
    other = root.parent / "elsewhere"
    other.mkdir(exist_ok=True)
    (other / "victim.txt").write_bytes(b"e")
    (root / "link").symlink_to(other)


def completed(result: Any) -> None:
    assert result.outcome == "completed", (result.outcome, result.error)


def test_a_caller_root_ends_as_it_began_and_old_names_are_ignored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    completed(run.go(output=False, staging=root))
    assert snapshot(root) == before
    completed(run.go(output=False, staging=root))  # a second run in the same root
    assert snapshot(root) == before
    assert (tmp_path / "elsewhere" / "victim.txt").read_bytes() == b"e"


def test_successive_runs_with_resident_sources_share_one_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    """A governor reroute reuses the caller's `staging_dir`; the old layout kept the source copies
    after the spawn, so the second rung failed at input staging."""
    root = tmp_path / "staging"
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    for _ in range(2):
        completed(run.go(output=False, staging=root))
        assert list(root.iterdir()) == []


def test_the_job_directory_is_private_and_gone_after_the_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    seen: list[dict[str, Any]] = []

    def on_spawn(_pid: int) -> None:
        jobs = [p for p in root.iterdir() if p.name.startswith(JOB)]
        assert len(jobs) == 1
        job = jobs[0]
        seen.append(
            {
                "mode": stat.S_IMODE(job.stat().st_mode),
                "payload": stat.S_IMODE((job / "payload.json").stat().st_mode),
                "names": sorted(p.name for p in job.iterdir()),
            }
        )

    result = run_pipeline_isolated(
        run.cfg,
        sources(run.cfg),
        engine_version=ENGINE_VERSION,
        staging_dir=root,
        on_spawn=on_spawn,
    )
    completed(result)
    assert seen and seen[0]["mode"] == 0o700 and seen[0]["payload"] == 0o600
    assert {"payload.json", "staging_output"} <= set(seen[0]["names"])
    assert list(root.iterdir()) == []


def test_without_a_staging_dir_the_engine_root_is_left_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    completed(run.go(output=False))
    assert list(scratch.iterdir()) == []


def short_write(monkeypatch: pytest.MonkeyPatch, fired: list[str], error: BaseException) -> None:
    """C4c: the source writer creates its file, then fails once with `error`."""
    real = _isolated_commit.arrow_adapter.write_table

    def write_table(*args: Any, **kwargs: Any) -> Any:
        real(*args, **kwargs)
        if not fired:
            fired.append("write_table")
            raise error
        return None

    monkeypatch.setattr(_isolated_commit.arrow_adapter, "write_table", write_table)


@pytest.mark.parametrize(
    "error",
    [OSError(errno.ENOSPC, "no space"), MemoryError(CANARY), KeyboardInterrupt()],
    ids=["E", "M", "I"],
)
def test_c4c_a_partial_source_file_never_blocks_the_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
    error: BaseException,
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    fired: list[str] = []
    with monkeypatch.context() as patch:
        short_write(patch, fired, error)
        with pytest.raises(type(error)):  # before the window the error is the caller's
            run.go(output=False, staging=root)
    assert fired
    assert snapshot(root) == before
    assert list(scratch.iterdir()) == []
    completed(run.go(output=False, staging=root))
    assert snapshot(root) == before


@pytest.mark.parametrize(
    "error", [OSError(errno.ENOSPC, "no space"), MemoryError(CANARY)], ids=["E", "M"]
)
def test_c10_a_failed_spawn_leaves_no_job_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
    error: BaseException,
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    fired: list[str] = []
    real = subprocess.Popen

    def popen(*args: Any, **kwargs: Any) -> Any:
        if not fired:
            fired.append("Popen")
            raise error
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(_isolated_run.subprocess, "Popen", popen)
        with pytest.raises(type(error)):
            run.go(output=False, staging=root)
    assert fired and snapshot(root) == before
    completed(run.go(output=False, staging=root))
    assert snapshot(root) == before


def test_c7_an_unserialisable_config_leaves_the_root_as_it_was(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    with pytest.raises(ValueError):
        run_pipeline_isolated(
            run.cfg,
            sources(run.cfg),
            engine_version=ENGINE_VERSION,
            staging_dir=root,
            # A real keyword: an unknown one is now a TypeError before the JSON check.
            run_pipeline_kwargs={"now_iso": object()},
        )
    assert snapshot(root) == before


def test_r3_a_removal_fault_on_the_job_directory_is_retried_in_the_second_pass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    root.mkdir(mode=0o700)
    run = Run(tmp_path, monkeypatch, [ints("t1", 10)], ceiling=HUGE)
    real, fired = shutil.rmtree, []

    def rmtree(path: Any, *args: Any, **kwargs: Any) -> Any:
        if JOB in str(path) and "staging_output" not in str(path) and not fired:
            fired.append(str(path))
            raise OSError(errno.ENOSPC, "no space")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    completed(run.go(output=False, staging=root))
    assert fired
    assert list(root.iterdir()) == []


def test_r5b_a_publication_stage_survives_one_failed_removal_then_goes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    """The spawn fails with a live stage and the first removal of that stage fails (E). The
    stage must be gone after the run: the owner retries in its second pass."""
    run = a_run(tmp_path, monkeypatch)
    real_rmtree, fired = shutil.rmtree, []

    def rmtree(path: Any, *args: Any, **kwargs: Any) -> Any:
        if STAGE in str(path) and not fired:
            fired.append(str(path))
            raise OSError(errno.ENOSPC, "no space")
        return real_rmtree(path, *args, **kwargs)

    def popen(*_a: Any, **_k: Any) -> Any:
        raise OSError(errno.EAGAIN, "no process")

    monkeypatch.setattr(shutil, "rmtree", rmtree)
    monkeypatch.setattr(_isolated_run.subprocess, "Popen", popen)
    with pytest.raises(OSError):
        run.go(output=True)
    assert fired
    run.nothing_left(True)


def test_begin_publication_requires_a_slot_and_discard_confirms_absence(tmp_path: Path) -> None:
    out = tmp_path / "pub" / "out"
    with fileaccess.CleanupLedger() as ledger:
        slot = ledger.defer()
        pub = _isolated_commit.begin_publication(out, PublicationRequest("op-slot"), slot)
        assert isinstance(pub, _isolated_commit.Publication)
        assert pub.stage.is_dir()
        assert pub.discard() is True
        assert not pub.stage.exists()
        assert slot.observation == _fdtree.OBSERVED_REMOVED
        assert pub.discard() is True  # idempotent once confirmed
    assert not out.exists()


def test_cleanup_evidence_is_the_recorded_outcome_not_a_lookup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    """A refused readback reports cleanup from the owner's record. No root predicate runs after
    the discard: one that raised would have replaced the classified result."""
    run = Run(tmp_path, monkeypatch, [ints("t1", 1000)], ceiling=1)
    real = Path.is_dir

    def is_dir(self: Path, *args: Any, **kwargs: Any) -> bool:
        if STAGE in str(self):
            raise AssertionError("a stage predicate ran during classification")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "is_dir", is_dir)
    result = run.go(output=True)
    assert result.outcome == "crashed"
    assert result.reason is not None
    assert result.reason.context.cleanup_state.value == "confirmed"
    run.nothing_left(True)
