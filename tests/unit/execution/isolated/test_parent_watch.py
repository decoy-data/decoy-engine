"""An uncapped child ends when its parent is gone."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest

from decoy_engine.execution.isolated import _parent_watch
from decoy_engine.fileaccess import host_is_darwin

# A generate job that runs for minutes, started through the real driver and worker.
_PARENT = """
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._isolated_run import run_pipeline_isolated
from decoy_engine.release import __version__

columns = [{"name": "n", "type": "faker", "faker_type": "name"}]
config = PipelineConfig.model_validate(
    {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {},
        "tables": [{"name": "t", "row_count": 30_000_000, "generate_columns": columns}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "unused.parquet"}},
    }
).model_dump()
run_pipeline_isolated(
    config,
    engine_version=__version__,
    on_spawn=lambda pid: print(pid, flush=True),
)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.skipif(not host_is_darwin(), reason="a child is watched only where it has no cap")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["term", "kill"])
@pytest.mark.parametrize("wait", [0.0, 6.0], ids=["while_importing", "while_working"])
def test_the_child_ends_when_only_the_parent_is_killed(sig: int, wait: float) -> None:
    parent = subprocess.Popen(  # noqa: S603 -- this interpreter and a fixed script
        [sys.executable, "-c", _PARENT], stdout=subprocess.PIPE, text=True
    )
    child = 0
    try:
        assert parent.stdout is not None
        child = int(parent.stdout.readline())
        time.sleep(wait)
        assert _alive(child), "the job ended by itself; make it longer"
        parent.send_signal(sig)
        parent.wait(timeout=10)
        deadline = time.monotonic() + 20
        while _alive(child) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not _alive(child)
    finally:
        parent.kill()
        parent.wait()
        if child and _alive(child):
            os.kill(child, signal.SIGKILL)


def test_no_watch_where_a_cap_holds_the_child(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[object] = []
    monkeypatch.setattr(_parent_watch, "cap_supported", lambda: True)
    monkeypatch.setattr(_parent_watch.threading, "Thread", lambda **kw: started.append(kw))
    _parent_watch.end_with_parent()
    assert started == []
