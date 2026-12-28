"""A finalizer that garbage collection runs inside a locked block does not hang the process.

Each script drops an object in a reference cycle, so only the collector can finalize it, and then
collects from inside the code that holds the lock. A hang is a failure of one test: the script runs
in its own process with a time limit.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from decoy_engine._inbox import Inbox

HEAD = """
import gc, os, sys
gc.disable()

class Cycle:
    def __init__(self, held):
        self.held, self.me = held, self

def collecting(base, method):
    "A `base` that collects garbage each time `method` runs."
    def run(self, *args):
        gc.collect()
        return getattr(base, method)(self, *args)
    return type("Collecting", (base,), {method: run})
"""

SCRATCH = """
from decoy_engine.fileaccess import _protected_dir
from decoy_engine.fileaccess._protected_dir import protected_scratch_dir
from decoy_engine.fileaccess._scratch import ScratchArena

def drop(kind):
    if kind == "arena":
        held = ScratchArena.fresh()
        path = held._root.path
    else:
        held = protected_scratch_dir("decoy-test-")
        path = str(held.__enter__())
    Cycle(held)
    return path

live = ScratchArena.fresh()
path = drop(sys.argv[1])
assert os.path.isdir(path)
_protected_dir._ISSUED = collecting(set, "__iter__")(_protected_dir._ISSUED)
assert _protected_dir._live_root(live._root.path) == live._root.path
assert not os.path.exists(path)
assert _protected_dir._live_root(path) is None
assert path not in set(_protected_dir._ISSUED)
"""

PROGRESS = """
from decoy_engine.progress import PhaseEvent, ProgressChannel
from decoy_engine.run_result import RunResultCollector
from decoy_engine.telemetry import SpanRecorder

class Batch:
    num_rows = nbytes = 5

class Counter:
    "The sequence source of a channel; it collects when the channel takes the next number."
    n = 100
    def __next__(self):
        gc.collect()
        self.n += 1
        return self.n
    __add__ = lambda self, _: next(self) and self

class Sink(list):
    on_event = list.append

spans = []
sink = {
    "channel": Sink(),
    "collector": RunResultCollector(),
    "recorder": SpanRecorder(spans.append),
}[sys.argv[1]]
channel = ProgressChannel(sink)

def abandon():
    "A stream that stops half read inside a phase, then drops: its cleanup reports to the sink."
    def stream():
        with channel.phase("mask", table="t"):
            yield from channel.count_rows("t", [Batch(), Batch()])
    held = stream()
    next(held)
    Cycle(held)

abandon()
if sys.argv[1] == "channel":
    channel._sequence = Counter()
elif sys.argv[1] == "collector":
    sink._phases = collecting(dict, "__setitem__")(sink._phases)
else:
    sink._open = collecting(dict, "__setitem__")(sink._open)
started = channel.phase_start("mask", table="u")
channel.phase_finish("mask", started, table="u", rows_out=3)

if sys.argv[1] == "channel":
    numbers = [e.sequence for e in sink if isinstance(e.sequence, int)]
    assert len(numbers) == len(set(numbers)) and len(sink) == 5, sink
elif sys.argv[1] == "collector":
    facts = sink.snapshot()
    assert facts.errored == {"t"} and facts.rate_rows == {"t": 5}
    assert facts.finished == {"u": 3}
else:
    assert sorted(span.ok for span in spans) == [False, True]
"""


@pytest.mark.parametrize(
    ("script", "case"),
    [
        pytest.param(SCRATCH, "arena", id="arena"),
        pytest.param(SCRATCH, "directory", id="directory"),
        pytest.param(PROGRESS, "channel", id="channel"),
        pytest.param(PROGRESS, "collector", id="collector"),
        pytest.param(PROGRESS, "recorder", id="recorder"),
    ],
)
def test_a_collected_object_does_not_wait_for_its_own_thread(
    tmp_path: Path, script: str, case: str
) -> None:
    env = {**os.environ, "TMPDIR": str(tmp_path)}
    try:
        done = subprocess.run(  # noqa: S603 - our own interpreter and script
            [sys.executable, "-W", "ignore", "-c", HEAD + script, case],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the finalizer waited for a lock that its own thread held")
    assert done.returncode == 0, done.stderr[-2000:]
    assert not any(tmp_path.iterdir()), "a folder is left"


def test_an_item_posted_under_the_lock_is_applied_in_order_after_it() -> None:
    seen: list[int] = []
    inbox: Inbox[int] = Inbox(seen.append)
    inbox.post(1)
    assert seen == [1]
    with inbox:
        inbox.post(2)
        inbox.post(3)
        assert seen == [1]
    assert seen == [1, 2, 3]


def test_an_item_posted_while_items_are_applied_waits_its_turn() -> None:
    seen: list[int] = []

    def apply(item: int) -> None:
        if item < 3:
            inbox.post(item + 1)
        seen.append(item)

    inbox: Inbox[int] = Inbox(apply)
    inbox.post(1)
    assert seen == [1, 2, 3]


def test_a_reader_sees_every_post_made_before_it() -> None:
    total = [0]
    inbox: Inbox[int] = Inbox(lambda n: total.__setitem__(0, total[0] + n))

    def work() -> None:
        for _ in range(2000):
            inbox.post(1)
            with inbox:
                pass

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with inbox:
        assert total == [8000]
    assert not inbox._items


def test_a_failure_to_apply_frees_the_lock() -> None:
    def apply(item: int) -> None:
        raise ValueError

    inbox: Inbox[int] = Inbox(apply)
    with pytest.raises(ValueError):
        inbox.post(1)
    inbox._items.append(1)
    with pytest.raises(ValueError), inbox:
        pass
    assert inbox._lock.acquire(blocking=False)


def test_a_reader_applies_what_another_thread_has_only_queued() -> None:
    """Between the two steps of `post`, a reader on another thread can get the lock first."""
    seen: list[int] = []
    inbox: Inbox[int] = Inbox(seen.append)
    inbox._items.append(1)
    with inbox:
        assert seen == [1]
