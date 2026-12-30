"""The staging folder of a subset run: its files are owner-only until publish, and a run that
fails leaves none of them, even when an interrupt arrives while the folder is being removed."""

from __future__ import annotations

import os
import signal
import stat
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.fileaccess import FileAccess
from decoy_engine.fileaccess._local import LocalOutputTxn
from decoy_engine.fileaccess._output import RootedOutputTxn
from decoy_engine.subset import _api, _materialize, run_subset
from tests.unit.subset._fixtures_inputs import request
from tests.unit.subset.conftest import JOB_SEED
from tests.unit.subset.test_select_subset import _open_policy, _parquet_inputs

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes and signals")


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


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.mark.parametrize("umask", [0o022, 0o002, 0o077, 0o477], ids=oct)
def test_staged_files_are_owner_only_until_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: FileAccess | None, umask: int
) -> None:
    staged: dict[str, int] = {}
    for cls in (LocalOutputTxn, RootedOutputTxn):
        real = cls.publish

        def publish(self: Any, real: Any = real) -> None:
            (stage,) = tmp_path.glob("results/_decoy_subset_stage_*")
            staged.update({p.name: _mode(p) for p in stage.iterdir()})
            staged["."] = _mode(stage)
            real(self)

        monkeypatch.setattr(cls, "publish", publish)
    (tmp_path / "results").mkdir()
    (tmp_path / "results").chmod(0o755)
    sources = _parquet_inputs(tmp_path)  # before the umask, which may take the owner's read
    previous = os.umask(umask)
    try:
        with open(tmp_path / "plain", "wb"):  # what a plain create gives under this umask
            pass
        out = _run(tmp_path, policy, sources)
    finally:
        os.umask(previous)

    files = sorted(p.name for p in out.iterdir())
    assert "subset-manifest.json" in files and len(files) > 2
    assert sorted(staged) == sorted([".", *files])
    assert {staged[name] for name in files} == {0o600}
    assert staged["."] == 0o700
    assert {_mode(out / name) for name in files} == {_mode(tmp_path / "plain")}
    assert _mode(tmp_path / "results") == 0o755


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
