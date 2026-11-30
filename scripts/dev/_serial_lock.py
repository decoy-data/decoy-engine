"""Run a command while holding a host-wide lock, for the serial pass of scripts/dev/gates.sh.

Usage: _serial_lock.py LOCK --out LOG -- CMD...

Serial tests assert on wall-clock, memory or CPU ratios, so two slots on one host must not run
their serial passes at the same time. This takes an exclusive flock on LOCK, points stdout and
stderr at LOG, and execs CMD. The child inherits the lock fd, so it holds the lock until it
exits, and the kernel drops it if the child dies. LOCK `off` runs CMD unlocked.

Env: GATES_SERIAL_LOCK_WAIT (seconds to wait, default 5400), GATES_SERIAL_POLL (default 5) and
GATES_SERIAL_HEARTBEAT (default 60) tune the wait loop. Exit codes: 75 wait bound passed,
2 bad usage or lock path, 127 CMD not found. Stdlib only, so it runs in any venv."""

from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path
from typing import NoReturn

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

DEFAULT_WAIT = 5400.0
DEFAULT_POLL = 5.0
DEFAULT_HEARTBEAT = 60.0


def _seconds(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    try:
        value = float(raw) if raw else default
    except ValueError:
        value = -1.0
    if not math.isfinite(value) or value <= 0:
        print(f"gates: {name} must be a positive number, got {raw!r}", file=sys.stderr)
        sys.exit(64)
    return value


def _try_lock(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _give_up(wait: float, path: Path) -> NoReturn:
    print(f"gates: serial pass lock wait over {wait:g} s: {path}", file=sys.stderr)
    sys.exit(75)


def _acquire(lock: str) -> int:
    path = Path(lock).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as exc:
        print(f"gates: serial pass lock cannot be opened: {path}: {exc.strerror}", file=sys.stderr)
        sys.exit(2)
    wait = _seconds("GATES_SERIAL_LOCK_WAIT", DEFAULT_WAIT)
    poll = _seconds("GATES_SERIAL_POLL", DEFAULT_POLL)
    beat = _seconds("GATES_SERIAL_HEARTBEAT", DEFAULT_HEARTBEAT)
    start = time.monotonic()
    next_beat = start + beat
    while not _try_lock(fd):
        left = wait - (time.monotonic() - start)
        if left <= 0:
            _give_up(wait, path)
        now = time.monotonic()
        if now >= next_beat:
            print(
                f"gates: serial pass waiting for {path} ({now - start:.0f} s)",
                file=sys.stderr,
                flush=True,
            )
            next_beat = now + beat
        time.sleep(min(poll, left))
        # Past the bound the command never starts, even when the lock came free during the sleep.
        if time.monotonic() - start >= wait:
            _give_up(wait, path)
    waited = time.monotonic() - start
    print(f"gates: serial pass got {path} after {waited:.0f} s", file=sys.stderr, flush=True)
    os.set_inheritable(fd, True)
    return fd


def main(argv: list[str]) -> int:
    if len(argv) < 5 or argv[1] != "--out" or argv[3] != "--" or not argv[4:]:
        print("usage: _serial_lock.py LOCK --out LOG -- CMD...", file=sys.stderr)
        return 2
    lock, out, cmd = argv[0], argv[2], argv[4:]
    if lock != "off" and not Path(lock).expanduser().is_absolute():
        # A relative path resolves against each tree the gate runs in: one lock per slot.
        print(
            f"gates: GATES_SERIAL_LOCK must be an absolute path or `off`, got {lock!r}",
            file=sys.stderr,
        )
        return 2
    if lock == "off":
        pass
    elif fcntl is None:
        print("gates: no fcntl on this platform, serial pass runs unlocked", file=sys.stderr)
    else:
        _acquire(lock)
    log = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    os.dup2(log, 1)
    os.dup2(log, 2)
    os.close(log)
    try:
        os.execvp(cmd[0], cmd)  # noqa: S606 -- the gate's own pytest command
    except OSError as exc:
        print(f"gates: serial pass command not runnable: {cmd[0]}: {exc.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
