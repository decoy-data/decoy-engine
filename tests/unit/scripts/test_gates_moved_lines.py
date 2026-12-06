"""MK-E1 A17: the sentry step of scripts/dev/gates.sh forwards the ratchet's moved-key lines.

A moved key passes without a baseline edit, so the reviewer sees it only if the gate prints the
line. Each case seeds a clone whose base commit already carries the move-aware checker, commits
one move, and runs the real gates.sh sentry step with a recording venv.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from _gates_harness import BASH, DEV, GIT, REPO, at_main, recording_venv
from _gates_harness import gates as run_gates
from test_gates_parallel import commit, parallel_clone

pytestmark = pytest.mark.skipif(BASH is None or GIT is None, reason="needs bash and git")

SID = "canonical-json-choke-point"
BASELINE = f"tests/sentry/baselines/{SID}.json"
OLD_KEY, NEW_KEY = "p/old.py::f", "p/new.py::f"
SRC = "src/decoy_engine/"
DEF = "def f(x):\n    return x + 1\n"
REASON = "reviewed on 2026-11-04, tracked for removal"
CHECKER_FILES = (
    "tests/sentry/_ratchet.py",
    "tests/sentry/layout/_moves.py",
    "tests/sentry/ratchet/_bounds.py",
    "tests/sentry/ratchet/_identity.py",
    "tests/sentry/ratchet/_integrity.py",
    "tests/sentry/ratchet/_rehome.py",
)
FILTER = "|[a-z0-9-]+: moved [^ ]+ -> [^ ]+ \\("


def _write(clone: Path, rel: str, text: str) -> None:
    (clone / rel).parent.mkdir(parents=True, exist_ok=True)
    (clone / rel).write_text(text, encoding="utf-8")


def _baseline(clone: Path, entries: dict[str, dict[str, str]]) -> None:
    body = {key: {"reason": REASON, **extra} for key, extra in entries.items()}
    doc = {"sentry_id": SID, "created_in": "S0", "entries": body}
    _write(clone, BASELINE, json.dumps(doc))


def move_clone(tmp_path: Path, declared: bool, extra_key: bool) -> Path:
    """A clone with one registered sentry, the base at origin/main and one def moved on HEAD."""
    clone = parallel_clone(tmp_path)
    for rel in CHECKER_FILES:
        shutil.copy2(REPO / rel, clone / rel)
    shutil.rmtree(clone / "tests/sentry/baselines")
    _write(
        clone,
        "scripts/dev/sentry_registry.toml",
        f'[[sentry]]\nid = "{SID}"\nbaseline = "{BASELINE}"\n',
    )
    _write(clone, f"{SRC}p/old.py", DEF)
    _baseline(clone, {OLD_KEY: {}})
    commit(clone, "base with the move-aware checker")
    at_main(clone)
    (clone / f"{SRC}p/old.py").unlink()
    _write(clone, f"{SRC}p/new.py", DEF + ("\ndef g(x):\n    return x\n" if extra_key else ""))
    entries = {NEW_KEY: {"moved_from": OLD_KEY} if declared else {}}
    if extra_key:
        entries["p/new.py::g"] = {}
    _baseline(clone, entries)
    commit(clone, "move one def")
    return clone


def moved_lines(out: str) -> list[str]:
    return re.findall(rf"sentry\| ratchet: {SID}: moved .*", out)


@pytest.mark.parametrize(
    "declared, proof",
    [(False, "inferred; same def, old site gone"), (True, "declared; old site gone")],
)
def test_the_gate_forwards_the_moved_line_on_a_passing_step(
    tmp_path: Path, declared: bool, proof: str
) -> None:
    clone = move_clone(tmp_path, declared, extra_key=False)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 0, out
    assert moved_lines(out) == [
        f"sentry| ratchet: {SID}: moved {OLD_KEY} -> {NEW_KEY} ({proof})"
    ], out


def test_the_gate_keeps_the_failing_exit_status_and_still_prints_the_line(tmp_path: Path) -> None:
    clone = move_clone(tmp_path, declared=False, extra_key=True)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 1, out
    assert re.search(r"\[sentry\] FAIL\(rc=97\)", out.split("-- branch --", 1)[-1]), out
    assert moved_lines(out), out


def test_without_the_filter_the_moved_line_is_not_forwarded(tmp_path: Path) -> None:
    clone = move_clone(tmp_path, declared=False, extra_key=False)
    gates = clone / "scripts/dev/gates.sh"
    text = gates.read_text(encoding="utf-8")
    assert FILTER in text, "the filter line this test removes is not in gates.sh"
    gates.write_text(text.replace(FILTER, ""), encoding="utf-8")
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 0, out
    assert moved_lines(out) == [], out
    assert (DEV / "gates.sh").read_text(encoding="utf-8").count(FILTER) == 1
