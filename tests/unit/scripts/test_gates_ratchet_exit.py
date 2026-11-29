"""A failing ratchet checker fails the sentry step on every gate path, whatever main shows."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from _gates_harness import BASH, GIT, at_main, recording_venv, report_module
from _gates_harness import gates as run_gates
from test_gates_parallel import commit, parallel_clone

pytestmark = pytest.mark.skipif(BASH is None or GIT is None, reason="needs bash and git")

STEP = ("--steps", "sentry", "--full")
CHECKER_RC = "97"

# Fails only with --with-base, so the baseline tree (run without the flag) stays green.
FAILING_CHECKER = "import sys\nsys.exit(3 if '--with-base' in sys.argv else 0)\n"


def clone_with_failing_checker(tmp_path: Path) -> Path:
    clone = parallel_clone(tmp_path)
    (clone / "scripts" / "dev" / "ratchet_check.py").write_text(FAILING_CHECKER)
    commit(clone, "stub checker")
    at_main(clone)
    return clone


def sentry_rc(out: str) -> str:
    match = re.search(r"\[sentry\] FAIL\(rc=(\d+)\)", out.split("-- branch --", 1)[-1])
    assert match, out
    return match.group(1)


def test_a_failing_checker_is_not_cleared_by_a_failure_shared_with_main(tmp_path: Path) -> None:
    """Main-shared serial failure plus a failing checker: the gate result is a failure."""
    clone = clone_with_failing_checker(tmp_path)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(
        clone, venv, *STEP, "--baseline", GATES_WORKERS="2", FAKE_SERIAL_FAIL="s_bad"
    )
    assert rc == 1, out
    assert sentry_rc(out) == CHECKER_RC, out


@pytest.mark.parametrize("workers", ["1", "2"])
def test_a_failing_checker_alone_fails_the_gate(tmp_path: Path, workers: str) -> None:
    """With no failing test anywhere, the checker exit is the only thing that can fail it."""
    clone = clone_with_failing_checker(tmp_path)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, *STEP, GATES_WORKERS=workers)
    assert rc == 1, out
    assert sentry_rc(out) == CHECKER_RC, out


def test_a_missing_checker_has_the_same_exit_code(tmp_path: Path) -> None:
    clone = parallel_clone(tmp_path)
    (clone / "scripts" / "dev" / "ratchet_check.py").unlink()
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, *STEP, GATES_WORKERS="1")
    assert rc == 1, out
    assert sentry_rc(out) == CHECKER_RC, out


def test_the_report_never_clears_the_checker_exit_code(tmp_path: Path) -> None:
    """Even when main has the same step failing the same way, rc 97 is branch-only."""
    out = tmp_path / "out"
    out.mkdir()
    for label in ("branch", "baseline"):
        (out / f"{label}.steps").write_text(f"sentry\t{CHECKER_RC}\tcmd\n")
    assert report_module().branch_only_steps(out) == ["sentry"]


def test_a_deleted_checker_fails_sentry_on_an_empty_shard(tmp_path: Path) -> None:
    """The only change from main is the checker's deletion: no test is selected, sentry still runs."""
    clone = parallel_clone(tmp_path)
    (clone / "scripts" / "dev" / "ratchet_check.py").unlink()
    commit(clone, "delete checker")
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--shard", "2/2", GATES_WORKERS="1")
    assert rc != 0, out
    assert sentry_rc(out) == CHECKER_RC, out
