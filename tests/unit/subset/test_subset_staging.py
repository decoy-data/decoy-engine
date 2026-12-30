"""A failed subset run leaves none of its staging folder, even when an interrupt arrives while the
folder is being removed, and the interrupt is not lost when the removal itself then fails."""

from __future__ import annotations

import errno
import os
import signal
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.fileaccess import FileAccess, _output
from decoy_engine.fileaccess._output import RootedOutputTxn, finish_through_interrupt
from decoy_engine.subset import _api, _materialize, run_subset
from tests.unit.subset._fixtures_inputs import request
from tests.unit.subset.conftest import JOB_SEED
from tests.unit.subset.test_select_subset import _open_policy, _parquet_inputs

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")


@pytest.fixture(params=["ambient", "strict"])
def policy(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[FileAccess | None]:
    return _open_policy(tmp_path) if request.param == "strict" else None


def _run(tmp_path: Path, policy: FileAccess | None, sources: Any = None) -> Path:
    req = request()
    out = tmp_path / "results" / "out"
    out.parent.mkdir(exist_ok=True)
    run_subset(
        sources=sources or _parquet_inputs(tmp_path),
        relationships=req.relationships,
        seeds=req.seeds,
        policy=req.policy,
        job_seed=JOB_SEED,
        engine_version="t",
        output_dir=out,
        file_access=policy,
    )
    return out


@pytest.fixture
def ctrl_c() -> Iterator[None]:
    """Python's own Ctrl-C handler: a test run started in the background inherits SIGINT ignored."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, previous)


def _interrupt_during_removal(monkeypatch: pytest.MonkeyPatch, times: int) -> list[str]:
    """Send a real SIGINT just before each of the first `times` removals of a staged file."""
    seen: list[str] = []
    real = os.unlink

    def unlink(path: Any, *args: Any, **kwargs: Any) -> None:
        name = os.path.basename(os.fspath(path))
        if name.endswith((".parquet", ".json")) and len(seen) < times:
            seen.append(name)
            signal.raise_signal(signal.SIGINT)
        real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    return seen


def _fail_on_the_second_table(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _materialize.arrow_adapter.write_output_table
    written: list[str] = []

    def write(table: Any, txn: Any, component: str) -> None:
        real(table, txn, component)
        written.append(component)
        if len(written) == 2:
            raise OSError("the disk went away")

    monkeypatch.setattr(_materialize.arrow_adapter, "write_output_table", write)


def _fail_after_the_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    real = _api.serial.write_text

    def write(txn: Any, component: str, text: str) -> None:
        real(txn, component, text)
        raise OSError("the disk went away")

    monkeypatch.setattr(_api.serial, "write_text", write)


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("fail", [_fail_on_the_second_table, _fail_after_the_manifest])
def test_an_interrupt_waits_for_the_staging_folder_to_be_removed(
    ctrl_c: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: FileAccess | None,
    fail: Any,
    times: int,
) -> None:
    fail(monkeypatch)
    seen = _interrupt_during_removal(monkeypatch, times)

    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, policy)

    assert len(seen) == times
    assert list((tmp_path / "results").iterdir()) == []


def test_a_failure_with_no_interrupt_still_raises_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: FileAccess | None
) -> None:
    _fail_after_the_manifest(monkeypatch)

    with pytest.raises(OSError, match="the disk went away"):
        _run(tmp_path, policy)

    assert list((tmp_path / "results").iterdir()) == []


def _chain(error: BaseException) -> list[str]:
    """The texts of `error` and everything in its context chain."""
    texts: list[str] = []
    link: BaseException | None = error
    while link is not None:
        texts.append(f"{type(link).__name__}: {link}")
        link = link.__context__
    return texts


def test_the_job_error_stays_visible_behind_the_interrupt(
    ctrl_c: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: FileAccess | None
) -> None:
    _fail_after_the_manifest(monkeypatch)
    _interrupt_during_removal(monkeypatch, 1)

    with pytest.raises(KeyboardInterrupt) as stopped:
        _run(tmp_path, policy)

    assert "OSError: the disk went away" in _chain(stopped.value)


def test_an_interrupt_is_not_lost_when_the_retry_fails(
    ctrl_c: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: FileAccess | None
) -> None:
    _fail_after_the_manifest(monkeypatch)
    real = os.unlink
    calls: list[str] = []

    def unlink(path: Any, *args: Any, **kwargs: Any) -> None:
        if os.path.basename(os.fspath(path)).endswith((".parquet", ".json")):
            calls.append(os.fspath(path))
            if len(calls) == 1:
                signal.raise_signal(signal.SIGINT)
            raise OSError(errno.EIO, "no more removing")
        real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)

    with pytest.raises(KeyboardInterrupt) as stopped:
        _run(tmp_path, policy)

    assert "OSError: the disk went away" in _chain(stopped.value)


@pytest.mark.parametrize("when", ["before", "after"])
def test_an_interrupt_around_the_folder_removal_is_raised_and_the_descriptor_closed(
    ctrl_c: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: FileAccess | None,
    when: str,
) -> None:
    _fail_after_the_manifest(monkeypatch)
    held: list[int] = []
    closed: list[int] = []
    begin, close, rmdir = RootedOutputTxn.__init__, _output._close, os.rmdir
    sent: list[str] = []

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        begin(self, *args, **kwargs)
        held.append(self._state.stage_fd)

    def closing(fd: int) -> None:
        closed.append(fd)
        close(fd)

    def removing(path: Any, *args: Any, **kwargs: Any) -> None:
        first = "_decoy_subset_stage_" in os.fspath(path) and not sent
        if first and when == "before":
            sent.append(when)
            signal.raise_signal(signal.SIGINT)
        rmdir(path, *args, **kwargs)
        if first and when == "after":
            sent.append(when)
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(RootedOutputTxn, "__init__", init)
    monkeypatch.setattr(_output, "_close", closing)
    monkeypatch.setattr(os, "rmdir", removing)

    with pytest.raises(KeyboardInterrupt):
        _run(tmp_path, policy)

    assert sent == [when]
    assert list((tmp_path / "results").iterdir()) == []
    assert set(held) <= set(closed)


@pytest.mark.parametrize("error", [OSError(errno.EIO, "gone bad"), FileNotFoundError("gone")])
def test_the_helper_raises_the_pending_interrupt_over_the_cleanup_error(error: OSError) -> None:
    outcomes: list[BaseException] = [KeyboardInterrupt(), error]

    def step() -> None:
        raise outcomes.pop(0)

    with pytest.raises(KeyboardInterrupt) as stopped:
        try:
            raise ValueError("the job")
        except ValueError:
            finish_through_interrupt(step)

    assert stopped.value.__context__ is error
    assert isinstance(error.__context__, ValueError)


def test_the_helper_passes_a_cleanup_error_on_when_nothing_interrupted() -> None:
    def step() -> None:
        raise OSError("only this")

    with pytest.raises(OSError, match="only this"):
        finish_through_interrupt(step)


def test_a_memory_error_in_a_retry_still_leaves_as_one_with_the_interrupt_behind_it() -> None:
    interrupt = KeyboardInterrupt()
    outcomes: list[BaseException] = [interrupt, MemoryError()]

    def step() -> None:
        raise outcomes.pop(0)

    with pytest.raises(MemoryError) as stopped:
        finish_through_interrupt(step)

    assert stopped.value.__context__ is interrupt
