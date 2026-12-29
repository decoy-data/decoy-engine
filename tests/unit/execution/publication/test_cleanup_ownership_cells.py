"""Five fault cells on the isolated driver's cleanup owner, beside the matrix.

Each cell injects one fault into the real call, with the fake child and real staging, and checks
the matrix oracle: the verdict, no residue, a caller root that ends as it began, and a same-root
retry that completes. See `test_cleanup_ownership_matrix.py` for the layout and the helpers.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import fileaccess
from decoy_engine.execution import _governor, _isolated_run
from decoy_engine.execution._isolated_commit import publish_resident
from decoy_engine.fileaccess import _fdtree
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.publication import PublicationRequest
from decoy_engine.reasons import PublicationState
from tests.unit.execution.publication._isolated_support import (
    ENGINE_VERSION,
    install_fake_worker,
    job,
    sources,
    spec_table,
)
from tests.unit.execution.publication.test_cleanup_ownership_matrix import (
    STAGE,
    completed,
    populated,
    snapshot,
)
from tests.unit.execution.publication.test_isolated_commit_memory import (
    BEFORE_TEXT,
    CANARY,
    a_run,
    memory,
)
from tests.unit.execution.publication.test_isolated_readback_cap import (
    ints,
    scratch,  # noqa: F401  (fixture)
)
from tests.unit.publication._publish_support import stages_left

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX isolated route")


def test_governor_reroute_after_an_oom_kill_leaves_the_caller_root_unchanged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    """The first rung's child dies by SIGKILL (`oom_killed`); the second rung reuses the caller's
    `staging_dir` with the same resident sources and completes."""
    install_fake_worker(tmp_path, monkeypatch)
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    cfg = job(tmp_path, 10)
    real, spawned = subprocess.Popen, []

    def popen(cmd: Any, *args: Any, **kwargs: Any) -> Any:
        spawned.append(1)
        if len(spawned) == 1:
            cmd = [sys.executable, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(_isolated_run.subprocess, "Popen", popen)
    outcome = _governor.run_job_with_governor(
        cfg,
        sources(cfg),
        budget_bytes=1 << 30,
        engine_version=ENGINE_VERSION,
        staging_dir=root,
    )
    assert len(spawned) == 2
    assert outcome.outcome == "completed", outcome
    assert len(outcome.trips) == 1 and outcome.trips[0].reroute_to is not None
    assert snapshot(root) == before
    assert list(scratch.iterdir()) == []


def fail_in_rmtree(
    monkeypatch: pytest.MonkeyPatch, leaf: str, error: BaseException, fired: list[str]
) -> None:
    """Make the first `shutil.rmtree` of a path ending in `leaf` raise `error`."""
    real = shutil.rmtree

    def rmtree(path: Any, *args: Any, **kwargs: Any) -> Any:
        if str(path).endswith(leaf) and not fired:
            fired.append(str(path))
            raise error
        return real(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree)


def spy_remove_attempt(
    monkeypatch: pytest.MonkeyPatch, on_call: Callable[[str], None] | None = None
) -> list[str]:
    seen: list[str] = []
    real = fileaccess.CleanupLedger.remove_attempt

    def remove_attempt(self: Any, operand: str, *args: Any, **kwargs: Any) -> Any:
        seen.append(operand)
        if on_call is not None:
            on_call(operand)
        return real(self, operand, *args, **kwargs)

    monkeypatch.setattr(fileaccess.CleanupLedger, "remove_attempt", remove_attempt)
    return seen


def test_r1a_e_a_failed_early_discard_is_ignored_and_the_ledger_finishes_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = a_run(tmp_path, monkeypatch)
    fired: list[str] = []
    attempts = spy_remove_attempt(monkeypatch)
    with monkeypatch.context() as patch:
        fail_in_rmtree(patch, "staging_output", OSError(errno.ENOSPC, "no space"), fired)
        completed(run.go(output=False, staging=root))
    assert fired
    assert any(a.endswith("staging_output") for a in attempts)  # the early discard ran there
    assert snapshot(root) == before
    assert list(scratch.iterdir()) == []
    completed(run.go(output=False, staging=root))
    assert snapshot(root) == before


def test_r1a_m_a_memory_fault_in_the_early_discard_is_the_not_published_reserve(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = a_run(tmp_path, monkeypatch)
    fired: list[str] = []
    real_lstat = os.lstat
    armed: list[str] = []

    def lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        # Inside the early discard only: `shutil.rmtree` treats any error from its first lstat as
        # ignorable on 3.10 and 3.11, so a discard that calls it directly would swallow this.
        if armed and str(path) == armed[0] and not fired:
            fired.append(str(path))
            raise MemoryError(CANARY)
        return real_lstat(path, *args, **kwargs)

    def arm(operand: str) -> None:
        if operand.endswith("staging_output"):
            armed.append(operand)

    spy_remove_attempt(monkeypatch, arm)
    with monkeypatch.context() as patch:
        patch.setattr(os, "lstat", lstat)
        result = run.go(output=False, staging=root)
    assert fired
    memory(result, PublicationState.NOT_PUBLISHED, BEFORE_TEXT)
    assert snapshot(root) == before
    assert list(scratch.iterdir()) == []
    completed(run.go(output=False, staging=root))
    assert snapshot(root) == before


def test_c8a_e_a_marker_write_refused_with_enospc_leaves_no_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    root = tmp_path / "staging"
    populated(root)
    before = snapshot(root)
    run = a_run(tmp_path, monkeypatch)
    fired: list[str] = []
    real = _fdtree._write_marker

    def write_marker(*args: Any, **kwargs: Any) -> Any:
        if not fired:
            fired.append("marker")
            raise OSError(errno.ENOSPC, "no space")
        return real(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(_fdtree, "_write_marker", write_marker)
        result = run.go(output=True, staging=root)
    assert fired
    assert result.outcome == "crashed"
    receipt = result.publication_receipt
    assert receipt is not None and receipt.outcome == "failed"
    assert "ENOSPC" in str(receipt.os_error)
    assert not (tmp_path / "fake-worker-ran").exists()
    run.nothing_left(True)
    assert snapshot(root) == before
    assert list(scratch.iterdir()) == []
    completed(run.go(output=True, staging=root))
    assert snapshot(root) == before


def test_resident_r5_e_the_original_receipt_is_kept_and_the_second_discard_removes_the_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A staging write fails with ENOSPC, and the first removal of the stage fails too (E). The
    receipt still reports the write; the owner's second attempt removes the stage."""
    out = tmp_path / "pub" / "out"
    tables = {"t1": spec_table(ints("t1", 10))}
    request = PublicationRequest("op-resident")
    fired, wrote = [], []
    real_write = arrow_adapter.write_output_table

    def write_output_table(*args: Any, **kwargs: Any) -> Any:
        if not wrote:
            wrote.append("write")
            raise OSError(errno.ENOSPC, "no space")
        return real_write(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(arrow_adapter, "write_output_table", write_output_table)
        real_rmtree = shutil.rmtree

        def rmtree(path: Any, *args: Any, **kwargs: Any) -> Any:
            if STAGE in str(path) and not fired:
                fired.append(str(path))
                raise OSError(errno.EIO, "io")
            return real_rmtree(path, *args, **kwargs)

        patch.setattr(shutil, "rmtree", rmtree)
        receipt, observation = publish_resident(out, tables, request)
    assert wrote and fired
    assert receipt.outcome == "failed" and receipt.operation_id == "op-resident"
    assert "ENOSPC" in str(receipt.os_error)
    assert observation == fileaccess.OBSERVED_REMOVED
    assert not out.exists()
    assert stages_left(out.parent) == []
    receipt, observation = publish_resident(out, tables, request)  # same-root retry
    assert receipt.outcome == "published", receipt
    assert (out / "t1.parquet").is_file()


def test_staging_output_is_a_private_directory_before_the_child_starts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scratch: Path,  # noqa: F811
) -> None:
    """The driver makes `staging_output` through the ledger, owner-only, before it spawns."""
    run = a_run(tmp_path, monkeypatch)
    real = _isolated_run._spawn_and_classify
    seen: list[tuple[bool, int]] = []

    def spawn(
        config: Any, payload_path: Path, staging_output_dir: Path, *args: Any, **kwargs: Any
    ) -> Any:
        info = staging_output_dir.lstat()
        seen.append((stat.S_ISDIR(info.st_mode), stat.S_IMODE(info.st_mode)))
        return real(config, payload_path, staging_output_dir, *args, **kwargs)

    monkeypatch.setattr(_isolated_run, "_spawn_and_classify", spawn)
    completed(run.go(output=False))
    assert seen == [(True, 0o700)]
