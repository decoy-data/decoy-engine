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
import time
from pathlib import Path

import pytest

from decoy_engine.progress import SINK_LOCK, PhaseEvent, ProgressChannel, TerminalEvent
from decoy_engine.run_result import RunResultCollector
from decoy_engine.telemetry import SpanRecorder

HEAD = """
import gc, os, sys
gc.disable()

class Cycle:
    def __init__(self, held):
        self.held, self.me = held, self

def collecting(base, *methods):
    "A `base` that collects garbage before and after each of `methods`."
    def around(method):
        def run(self, *args):
            gc.collect()
            result = getattr(base, method)(self, *args)
            gc.collect()
            return result
        return run
    return type("Collecting", (base,), {m: around(m) for m in methods})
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
        held = protected_scratch_dir(prefix="decoy-test-")
        path = str(held.__enter__())
    Cycle(held)
    return path

class Late(set):
    "Collects just after a lookup took its copy, so what it finds can be gone."
    def copy(self):
        found = set(self)
        gc.collect()
        return found

live = ScratchArena.fresh()
for kind in (collecting(set, "copy", "__iter__"), Late):
    path = drop(sys.argv[1])
    assert os.path.isdir(path)
    _protected_dir._ISSUED = kind(set(_protected_dir._ISSUED))
    asked = live._root.path if kind is not Late else path
    expected = asked if kind is not Late else None
    assert _protected_dir._live_root(asked) == expected
    assert not os.path.exists(path)
    assert path not in set(_protected_dir._ISSUED)
assert _protected_dir._live_root(live._root.path) == live._root.path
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
    sink._started = collecting(set, "add")(sink._started)
    sink._finished = collecting(dict, "__setitem__")()
else:
    sink._open = collecting(dict, "__setitem__", "pop", "items")(sink._open)
started = channel.phase_start("mask", table="u")
channel.phase_finish("mask", started, table="u", rows_out=3)
abandon()

if sys.argv[1] == "channel":
    gc.collect()
    numbers = [e.sequence for e in sink]
    assert len(numbers) == len(set(numbers)) == 8, numbers
elif sys.argv[1] == "collector":
    gc.collect()
    facts = sink.snapshot()
    assert facts.errored == {"t"} and facts.finished == {"u": 3}
    assert facts.rate_rows == {"t": 5} and set(facts.elapsed) == {"t", "u"}
    assert len(sink._timed) == 3
else:
    sink.close()  # the second stream is collected inside it, and it has ended already
    assert sorted(span.ok for span in spans) == [False, False, True]
    assert sink.unmatched == sink.dropped == 0 and not sink._open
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


def test_a_nested_event_during_close_delivers_each_span_once() -> None:
    """The callback ends the recorder again, as a caller that cleans up twice does."""
    spans: list[object] = []

    def on_span(span: object) -> None:
        spans.append(span)
        recorder.on_event(PhaseEvent("mask", "finish", table="a"))
        recorder.close()

    recorder = SpanRecorder(on_span)
    for table in ("a", "b"):
        recorder.on_event(PhaseEvent("mask", "start", table=table))
    done = threading.Thread(target=recorder.close, daemon=True)
    done.start()
    done.join(20)
    assert not done.is_alive()
    assert len(spans) == 2
    assert recorder.callback_failures == recorder.unmatched == 0


def test_a_caller_s_code_runs_without_the_shared_lock() -> None:
    """Another thread takes the lock inside the callback: it is free, so no run waits for it."""
    free: list[bool] = []

    def on_span(span: object) -> None:
        def take() -> None:
            free.append(SINK_LOCK.acquire(timeout=20))
            SINK_LOCK.release()

        other = threading.Thread(target=take)
        other.start()
        other.join()

    recorder = SpanRecorder(on_span)
    for table in ("a", "b"):
        recorder.on_event(PhaseEvent("mask", "start", table=table))
    recorder.on_event(PhaseEvent("mask", "finish", table="a"))
    recorder.close()
    assert free == [True, True]


def test_a_thread_reads_its_own_event_right_after_it() -> None:
    recorder = SpanRecorder(lambda span: None)
    read: list[str | None] = []

    def post() -> None:
        recorder.on_event(TerminalEvent("ok"))
        read.append(recorder.terminal_status)

    with SINK_LOCK:  # this thread is in the middle of a change
        thread = threading.Thread(target=post, daemon=True)
        thread.start()
        time.sleep(0.2)
        assert read == []
    thread.join(20)
    assert read == ["ok"]


@pytest.mark.parametrize("large", [1e300, 10**400], ids=["float", "integer"])
@pytest.mark.parametrize("field", ["ts", "elapsed_s"])
def test_a_time_too_large_for_nanoseconds_costs_no_span(field: str, large: float) -> None:
    """The limit is two spans: one that is lost after it took its slot would cost a later one."""
    spans: list[object] = []
    recorder = SpanRecorder(spans.append, max_spans=2)
    for table in ("a", "b"):
        recorder.on_event(PhaseEvent("mask", "start", table=table))
    end = PhaseEvent("mask", "finish", table="a")
    object.__setattr__(end, field, large)  # `elapsed_s` is checked when an event is made
    recorder.on_event(end)
    recorder.on_event(PhaseEvent("mask", "finish", table="b"))
    assert len(spans) == 2 and recorder.dropped == 0


def test_a_start_too_large_for_nanoseconds_is_taken() -> None:
    spans: list[object] = []
    recorder = SpanRecorder(spans.append)
    recorder.on_event(PhaseEvent("mask", "start", table="a", ts=10**400))
    recorder.on_event(PhaseEvent("mask", "finish", table="a"))
    assert len(spans) == 1


def test_a_snapshot_holds_the_whole_of_an_event_that_falls_into_it() -> None:
    """A finalizer in the snapshot's own thread passes the reentrant lock."""
    collector = RunResultCollector()
    late = [PhaseEvent("mask", "error", table="t", elapsed_s=2.0)]

    class Timed(list):  # type: ignore[type-arg]
        def copy(self) -> list[object]:
            found = list(self)
            if late:
                collector.on_event(late.pop())
            return found

    collector._timed = Timed()
    facts = collector.snapshot()
    assert facts.errored == {"t"}
    assert facts.elapsed == {"t": 2.0} and facts.phases == (("mask", 2.0),)


def test_event_numbers_are_unique_and_in_order_for_each_thread() -> None:
    """No finalizer emits here, so the events of one thread do not overlap."""
    seen: list[tuple[int, int | None]] = []

    class Sink:
        def on_event(self, event: PhaseEvent) -> None:
            seen.append((threading.get_ident(), event.sequence))

    channel = ProgressChannel(Sink())
    ready = threading.Barrier(4)

    def work() -> None:
        ready.wait()
        for _ in range(500):
            channel.emit(PhaseEvent("mask", "start"))

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(n for _, n in seen) == list(range(1, 2001))
    for ident in {i for i, _ in seen}:
        own = [n for i, n in seen if i == ident]
        assert own == sorted(own)


def test_an_event_emitted_while_another_is_built_arrives_first() -> None:
    """The first one has its number already when the nested one is emitted and delivered."""
    arrived: list[int | None] = []

    class Sink:
        def on_event(self, event: PhaseEvent) -> None:
            arrived.append(event.sequence)

    class Numbers:
        nested = False

        def __next__(self) -> int:
            if self.nested:
                return 2
            self.nested = True
            channel.emit(PhaseEvent("mask", "finish"))
            return 1

    channel = ProgressChannel(Sink())
    channel._sequence = Numbers()
    channel.emit(PhaseEvent("mask", "start"))
    assert arrived == [2, 1]


def test_events_of_two_threads_can_arrive_out_of_order() -> None:
    """The channel promises no order between threads: a slow sink call holds nobody else up."""
    arrived: list[int | None] = []
    entered, leave = threading.Event(), threading.Event()

    class Sink:
        def on_event(self, event: PhaseEvent) -> None:
            if event.sequence == 1:
                entered.set()
                leave.wait(20)
            arrived.append(event.sequence)

    channel = ProgressChannel(Sink())
    slow = threading.Thread(target=channel.emit, args=(PhaseEvent("mask", "start"),))
    slow.start()
    assert entered.wait(20)
    channel.emit(PhaseEvent("mask", "finish"))
    leave.set()
    slow.join(20)
    assert arrived == [2, 1]
