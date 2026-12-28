"""The deadline of a Postgres session: it fires once, and cancelling it never waits."""

from __future__ import annotations

import subprocess
import sys
import threading

from decoy_engine.connectors._postgres_session import Deadline


class _Conn:
    def __init__(self) -> None:
        self.interrupted = threading.Event()

    def interrupt(self) -> None:
        self.interrupted.set()


def test_a_passed_deadline_interrupts_the_connection() -> None:
    conn, deadline = _Conn(), Deadline(0)
    deadline.arm(conn)
    assert conn.interrupted.wait(10)
    assert deadline.expired.is_set()
    deadline.cancel()  # after the fact: nothing to wait for


def test_a_cancelled_deadline_ends_without_an_interrupt() -> None:
    before = set(threading.enumerate())
    conn, deadline = _Conn(), Deadline(3600)
    deadline.arm(conn)
    (waiting,) = set(threading.enumerate()) - before
    deadline.cancel()
    deadline.cancel()
    waiting.join(10)
    assert not waiting.is_alive()
    assert not deadline.expired.is_set() and not conn.interrupted.is_set()


# Cancels from the deadline thread at each line it runs in `threading`, as a finalizer can. With a
# plain lock held there, the cancel waits for its own thread.
_CANCEL_ON_ITS_OWN_THREAD = """
import threading
from decoy_engine.connectors._postgres_session import Deadline

deadline = Deadline(1)
fired = threading.Event()
class Conn:
    def interrupt(self):
        fired.set()
def trace(frame, event, arg):
    if event == "line" and frame.f_code.co_filename == threading.__file__:
        owner = frame.f_locals.get("self")
        if isinstance(owner, threading.Event) and frame.f_code.co_name in ("wait", "set"):
            deadline.cancel()
    return trace
threading.settrace(trace)
deadline.arm(Conn())
threading.settrace(None)
for thread in threading.enumerate():
    if thread is not threading.main_thread():
        thread.join(20)
        assert not thread.is_alive(), "the deadline thread waits for itself"
"""


def test_a_cancel_on_the_deadline_thread_does_not_wait_for_itself() -> None:
    ran = subprocess.run(  # noqa: S603 - a fixed script under this interpreter
        [sys.executable, "-c", _CANCEL_ON_ITS_OWN_THREAD],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
