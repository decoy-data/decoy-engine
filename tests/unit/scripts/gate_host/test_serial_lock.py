"""The host lock around the serial pass of scripts/dev/gates.sh (TEST-SPEED--serial-lock).

Serial tests assert on wall-clock, memory or CPU ratios, so two slots on one host must not run
their serial passes at the same moment. `_serial_lock.py` takes an flock on a host file and
then execs the pytest command, so the child holds the lock until it exits."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
HELPER = REPO / "scripts" / "dev" / "_serial_lock.py"
FAST = {"GATES_SERIAL_POLL": "0.1"}


def start(lock: str | Path, out: Path, code: str, **env: str) -> subprocess.Popen[str]:
    import os

    return subprocess.Popen(  # noqa: S603 -- argv is test literals
        [
            sys.executable,
            str(HELPER),
            str(lock),
            "--out",
            str(out),
            "--",
            sys.executable,
            "-c",
            code,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**os.environ, **FAST, **env},
    )


def stamp(path: Path, tag: str) -> str:
    return f"import time; open({str(path)!r}, 'a').write('{tag} %f\\n' % time.time())"


def wait_for(path: Path, polls: int = 200) -> None:
    for _ in range(polls):
        if path.exists():
            return
        time.sleep(0.05)


def test_second_holder_waits_then_runs(tmp_path: Path) -> None:
    lock, marks = tmp_path / "l", tmp_path / "marks"
    first = start(
        lock,
        tmp_path / "a.log",
        stamp(marks, "a-start") + "; time.sleep(1.5); " + stamp(marks, "a-end"),
    )
    wait_for(marks)
    second = start(lock, tmp_path / "b.log", stamp(marks, "b-start"))
    assert first.wait(30) == 0 and second.wait(30) == 0
    tags = [ln.split()[0] for ln in marks.read_text().splitlines()]
    assert tags == ["a-start", "a-end", "b-start"], tags


def test_heartbeat_while_waiting(tmp_path: Path) -> None:
    lock = tmp_path / "l"
    holder = start(lock, tmp_path / "a.log", "import time; time.sleep(2.5)")
    time.sleep(0.5)
    waiter = start(lock, tmp_path / "b.log", "pass", GATES_SERIAL_HEARTBEAT="1")
    _out, err = waiter.communicate(timeout=30)
    holder.wait(30)
    assert "gates: serial pass waiting for" in err and str(lock) in err, err


def test_wait_bound_exits_75(tmp_path: Path) -> None:
    lock = tmp_path / "l"
    holder = start(lock, tmp_path / "a.log", "import time; time.sleep(4)")
    time.sleep(0.5)
    waiter = start(lock, tmp_path / "b.log", "pass", GATES_SERIAL_LOCK_WAIT="1")
    _out, err = waiter.communicate(timeout=30)
    assert waiter.returncode == 75, err
    assert f"gates: serial pass lock wait over 1 s: {lock}" in err, err
    holder.wait(30)


def test_off_runs_unlocked(tmp_path: Path) -> None:
    lock, marks = tmp_path / "l", tmp_path / "marks"
    holder = start(lock, tmp_path / "a.log", "import time; time.sleep(3)")
    time.sleep(0.5)
    unlocked = start("off", tmp_path / "b.log", stamp(marks, "b-start"))
    assert unlocked.wait(2.5) == 0, "an `off` run must not wait for the holder"
    holder.wait(30)


def test_child_output_goes_to_log(tmp_path: Path) -> None:
    log = tmp_path / "out.log"
    proc = start(
        tmp_path / "l", log, "import sys; print('to-out'); print('to-err', file=sys.stderr)"
    )
    out, err = proc.communicate(timeout=30)
    assert proc.returncode == 0
    text = log.read_text()
    assert "to-out" in text and "to-err" in text, text
    assert "to-out" not in out + err and "to-err" not in err, (out, err)
    assert "waiting for" not in text


def test_missing_command_exits_127(tmp_path: Path) -> None:
    proc = subprocess.run(  # noqa: S603 -- argv is test literals
        [
            sys.executable,
            str(HELPER),
            str(tmp_path / "l"),
            "--out",
            str(tmp_path / "o"),
            "--",
            "no-such-cmd-xyz",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 127, proc.stderr
