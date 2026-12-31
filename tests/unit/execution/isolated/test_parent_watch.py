"""An uncapped child ends when its parent is gone."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from decoy_engine.execution.isolated import _parent_watch
from decoy_engine.fileaccess import host_is_darwin

# The real worker, started as the driver starts it, on a payload that never arrives: a pipe with
# no writer holds it at the read, after the watch has started.
_PARENT = """
import subprocess, sys, time

child = subprocess.Popen(
    [sys.executable, "-m", "decoy_engine.execution._isolated_worker", sys.argv[1]]
)
print(child.pid, flush=True)
time.sleep(600)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.serial  # waits on real processes
@pytest.mark.skipif(not host_is_darwin(), reason="a child is watched only where it has no cap")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["term", "kill"])
@pytest.mark.parametrize("wait", [0.0, 6.0], ids=["while_importing", "while_working"])
def test_the_child_ends_when_only_the_parent_is_killed(
    tmp_path: Path, sig: int, wait: float
) -> None:
    payload = tmp_path / "payload.json"
    os.mkfifo(payload)
    parent = subprocess.Popen(  # noqa: S603 -- this interpreter and a fixed script
        [sys.executable, "-c", _PARENT, str(payload)], stdout=subprocess.PIPE, text=True
    )
    child = 0
    try:
        assert parent.stdout is not None
        child = int(parent.stdout.readline())
        time.sleep(wait)
        assert _alive(child), "the worker ended before its parent did"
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
