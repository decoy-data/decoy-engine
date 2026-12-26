"""Runs of one pipeline that overlap: `DeliveryStage.open(names_later=...)`.

Every run binds its own folder and the pointer ends on the latest run id, in any order of opening
and delivering. The rule judges what the pointer holds under the lock. Without the rule a moved
pointer still refuses the run (`../test_delivery_stage.py`).
"""

from __future__ import annotations

import itertools
import re
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from decoy_engine.publication import DeliveryReceipt, DeliveryStage, PointerState
from decoy_engine.publication import _stage as stage_module
from decoy_engine.publication._current import HeldPointer
from tests.unit.publication._publish_support import DESCRIPTOR
from tests.unit.publication._stage_support import FAILED, MOVED, UNCERTAIN, Run, deliver, put

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX durable pointer")

CURRENT = DeliveryReceipt("delivered")
SUPERSEDED = DeliveryReceipt("delivered", superseded=True)
DOUBTFUL = DeliveryReceipt("uncertain", UNCERTAIN, superseded=True)
NOTHING = DeliveryReceipt("nothing")


def open_run(run: Run, run_id: str) -> DeliveryStage:
    """A stage under the rule, with one file; ids are `r<digit>` and order as text."""

    def names_later(value: str) -> bool | None:
        return value > run_id if re.fullmatch(r"r[0-9]", value) else None

    stage = run.open(run_id, names_later=names_later)
    put(stage, "a", "a.csv", run_id.encode())
    return stage


def bound(run: Run, run_id: str) -> bool:
    folder = run.folder / run_id
    return (folder / DESCRIPTOR).is_file() and (folder / "a.csv").read_bytes() == run_id.encode()


@pytest.mark.parametrize("order", list(itertools.permutations(["r1", "r2", "r3"])))
def test_overlapping_runs_all_deliver_and_the_pointer_names_the_latest(
    run: Run, order: tuple[str, ...]
) -> None:
    stages = {run_id: open_run(run, run_id) for run_id in ("r1", "r2", "r3")}
    best = ""
    for run_id in order:
        want = SUPERSEDED if run_id < best else CURRENT
        assert deliver(stages[run_id]) == want
        best = max(best, run_id)
        assert run.latest.read_bytes() == f"{best}\n".encode()
        assert stages[run_id].state == "delivered"
    assert all(bound(run, run_id) for run_id in stages)
    assert run.litter() == []


def test_a_later_run_that_delivered_before_this_one_opened_stays_current(run: Run) -> None:
    """The pointer has not moved since `open`, so a rule for moved pointers only would miss it."""
    assert deliver(open_run(run, "r2")) == CURRENT
    assert deliver(open_run(run, "r1")) == SUPERSEDED
    assert run.latest.read_bytes() == b"r2\n" and bound(run, "r1")


def test_a_pointer_that_was_removed_is_written_again(run: Run) -> None:
    run.latest.write_bytes(b"r0\n")
    stage = open_run(run, "r1")
    run.latest.unlink()
    assert deliver(stage) == CURRENT
    assert run.latest.read_bytes() == b"r1\n"


@pytest.mark.parametrize("raw", [b"garbage\n", b"r9", b"r9\nr9\n", b"\xff\n"])
def test_a_pointer_that_moved_to_no_run_id_refuses_before_the_bind(run: Run, raw: bytes) -> None:
    stage = open_run(run, "r1")
    run.latest.write_bytes(raw)
    called: list[str] = []
    receipt = deliver(stage, before=lambda: called.append("before"))
    assert receipt == DeliveryReceipt("nothing", MOVED) and called == []
    assert run.latest.read_bytes() == raw and list((run.folder / "r1").iterdir()) == []


def test_a_pointer_that_held_no_run_id_from_the_start_is_replaced(run: Run) -> None:
    run.latest.write_bytes(b"garbage\n")
    assert deliver(open_run(run, "r1")) == CURRENT
    assert run.latest.read_bytes() == b"r1\n"


def test_a_pointer_that_became_unreadable_refuses(run: Run) -> None:
    stage = open_run(run, "r1")
    run.latest.symlink_to("elsewhere")
    assert deliver(stage) == DeliveryReceipt("nothing", FAILED)
    assert run.latest.is_symlink() and list((run.folder / "r1").iterdir()) == []


def test_the_swap_still_compares_so_a_writer_that_ignores_the_lock_is_seen(run: Run) -> None:
    stage = open_run(run, "r5")
    run.latest.write_bytes(b"r1\n")
    receipt = deliver(stage, before=lambda: run.latest.write_bytes(b"r9\n"))
    assert receipt == DeliveryReceipt("nothing", MOVED)
    assert run.latest.read_bytes() == b"r9\n"


def test_a_superseded_run_that_cannot_bind_delivers_nothing(run: Run) -> None:
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")
    (run.folder / "r1" / "stray.txt").write_bytes(b"x")
    receipt = deliver(stage)
    assert receipt.state == "nothing" and not receipt.superseded
    assert run.latest.read_bytes() == b"r9\n"


def test_a_superseded_run_with_an_unconfirmed_bind_is_uncertain(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.latest.write_bytes(b"r9\n")
    commit = SimpleNamespace(outcome="commit_uncertain", reason_code="publication_commit_uncertain")
    monkeypatch.setattr(stage_module, "publish_unit", lambda *a, **k: commit)
    assert deliver(open_run(run, "r1")) == DOUBTFUL
    assert run.latest.read_bytes() == b"r9\n"


def test_a_replay_of_a_run_that_a_later_one_replaced_is_delivered_and_superseded(run: Run) -> None:
    assert deliver(open_run(run, "r1")) == CURRENT
    again = open_run(run, "r1")
    assert deliver(open_run(run, "r2")) == CURRENT
    assert deliver(again) == SUPERSEDED
    assert run.latest.read_bytes() == b"r2\n" and bound(run, "r1") and run.litter() == []


# -- interrupts: a superseded run is judged by its own bind, never by the pointer ---------------

_publish = stage_module.publish_unit


def _interrupted_deliver(stage: DeliveryStage, **kw: Any) -> list[DeliveryReceipt]:
    seen: list[DeliveryReceipt] = []
    with pytest.raises(KeyboardInterrupt):
        deliver(stage, reconcile=seen.append, **kw)
    return seen


def _stop(*args: Any, **kwargs: Any) -> Any:
    raise KeyboardInterrupt


def _publish_then_stop(*args: Any, **kwargs: Any) -> Any:
    _publish(*args, **kwargs)
    raise KeyboardInterrupt


@pytest.mark.parametrize(
    ("where", "want"),
    [("before_visible", NOTHING), ("publish_unit", NOTHING), ("after_bind", DOUBTFUL)],
)
def test_an_interrupt_of_a_superseded_run_is_judged_by_its_folder(
    run: Run, monkeypatch: pytest.MonkeyPatch, where: str, want: DeliveryReceipt
) -> None:
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")
    before: Any = lambda: None
    if where == "before_visible":
        before = _stop
    else:
        fault = _stop if where == "publish_unit" else _publish_then_stop
        monkeypatch.setattr(stage_module, "publish_unit", fault)
    assert _interrupted_deliver(stage, before=before) == [want]
    assert bound(run, "r1") is (want == DOUBTFUL)
    assert run.latest.read_bytes() == b"r9\n" and run.litter() == []


@pytest.mark.parametrize("replay", [False, True])
def test_an_interrupt_after_the_bind_was_reported_is_uncertain(
    run: Run, monkeypatch: pytest.MonkeyPatch, replay: bool
) -> None:
    """A replay that `publish_unit` accepted is this attempt's, though it filled no empty folder."""
    if replay:
        assert deliver(open_run(run, "r1")) == CURRENT
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")
    monkeypatch.setattr(stage_module, "DeliveryReceipt", _StopOnce(stage_module.DeliveryReceipt))
    assert _interrupted_deliver(stage) == [DOUBTFUL]


class _StopOnce:
    """Stands in for the receipt class and interrupts the first receipt built."""

    def __init__(self, real: Any) -> None:
        self.real, self.fired = real, False

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if not self.fired:
            self.fired = True
            raise KeyboardInterrupt
        return self.real(*args, **kwargs)


def test_an_interrupted_replay_is_not_credited_with_the_older_unit(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert deliver(open_run(run, "r1")) == CURRENT
    assert deliver(open_run(run, "r2")) == CURRENT
    again = open_run(run, "r1")
    monkeypatch.setattr(stage_module, "publish_unit", _stop)
    assert _interrupted_deliver(again) == [NOTHING]
    assert bound(run, "r1") and run.latest.read_bytes() == b"r2\n"


def test_a_folder_that_cannot_be_read_after_an_interrupted_bind_is_uncertain(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")

    def unreadable() -> bool:
        raise PermissionError(13, "/secret/path")

    def stop_and_hide(*args: Any, **kwargs: Any) -> Any:
        monkeypatch.setattr(stage._out, "is_empty_or_absent", unreadable)
        raise KeyboardInterrupt

    monkeypatch.setattr(stage_module, "publish_unit", stop_and_hide)
    assert _interrupted_deliver(stage) == [DOUBTFUL]


def test_a_run_folder_that_cannot_be_read_before_the_bind_refuses(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without that answer an interrupt inside the bind could report nothing over a full folder."""
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")

    def unreadable() -> bool:
        raise PermissionError(13, "/secret/path")

    monkeypatch.setattr(stage._out, "is_empty_or_absent", unreadable)
    assert deliver(stage) == DeliveryReceipt("nothing", FAILED)
    assert list((run.folder / "r1").iterdir()) == [] and run.litter() == []


def test_an_interrupted_bind_is_judged_by_the_folder_as_it_was_just_before(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.latest.write_bytes(b"r9\n")
    stage = open_run(run, "r1")
    marker = run.folder / "r1" / "marker"
    marker.write_bytes(b"")
    monkeypatch.setattr(stage_module, "publish_unit", _publish_then_stop)
    assert _interrupted_deliver(stage, before=marker.unlink) == [DOUBTFUL]
    assert bound(run, "r1") and run.latest.read_bytes() == b"r9\n"


@pytest.mark.parametrize("rule", [False, True])
def test_the_swap_compares_the_state_each_rule_judged(
    run: Run, monkeypatch: pytest.MonkeyPatch, rule: bool
) -> None:
    """Same bytes, new version: a store that compares versions must still see the strict rule's
    state from `open`, and the later-run rule's state from under the lock."""
    versions = iter(["at open", "under the lock"])
    monkeypatch.setattr(run.pointer, "read", lambda: PointerState(b"r0\n", next(versions)))
    seen: list[Any] = []

    def swap(self: HeldPointer, expected: PointerState, new: str) -> str:
        seen.append(expected.version)
        return "replaced"

    monkeypatch.setattr(HeldPointer, "swap", swap)
    if rule:
        stage = open_run(run, "r1")
    else:
        stage = run.open("r1")
        put(stage, "a", "a.csv", b"r1")
    assert deliver(stage) == CURRENT
    assert seen == ["under the lock" if rule else "at open"]


def test_the_rule_never_swaps_for_a_superseded_run(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.latest.write_bytes(b"r9\n")
    monkeypatch.setattr(HeldPointer, "swap", _stop)
    assert deliver(open_run(run, "r1")) == SUPERSEDED
