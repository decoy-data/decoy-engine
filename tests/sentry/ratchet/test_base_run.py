"""RG-E3: the gate runs the base copy of the ratchet checker (``ratchet_check.py --with-base``).

Rules consulted: universal, risk-and-exceptions, development-loop, testing, workspace-and-vcs.

A branch that edits the checker or its helpers can make its own copy pass. The base copy, taken
from the merge base with ``git archive``, judges the head tree instead. Each case builds a scratch
git repo that carries the real checker files, or a scratch clone for the gate-step cases.
Sentry ids, keys and decisions are synthetic.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tests.sentry.ratchet.test_integrity import DECISION, _commit, _tables
from tests.sentry.test_ratchet_check import (
    REG,
    ROOT,
    A,
    _baseline,
    _git,
    _grow,
    _registry,
    _write,
)

CHECKER = "scripts/dev/ratchet_check.py"
RATCHET = "tests/sentry/_ratchet.py"
HELPER_DIR = "tests/sentry/ratchet"
MOVES = "tests/sentry/layout/_moves.py"
SKIP_LINE = "ratchet: base has no checker, base run skipped"
WAIVED = "a: registry key bypass waived by checker_change"
ROW_KEYS_OLD = 'frozenset({"id", "baseline", "approved_growth"})'
ROW_KEYS_NEW = 'frozenset({"id", "baseline", "approved_growth", "bypass"})'


def _checker_files() -> list[str]:
    helpers = sorted(f"{HELPER_DIR}/{p.name}" for p in (ROOT / HELPER_DIR).glob("_*.py"))
    return [CHECKER, RATCHET, *helpers, MOVES]


def _install_checker(repo: Path) -> None:
    for rel in _checker_files():
        _write(repo, rel, (ROOT / rel).read_text(encoding="utf-8"))


@pytest.fixture
def full(repo: Path) -> Path:
    """The scratch repo with the real checker files committed on the base."""
    _install_checker(repo)
    _commit(repo, "checker on the base")
    return repo


def _head_only(repo: Path, base: str = "HEAD") -> subprocess.CompletedProcess[str]:
    """The head checker without ``--with-base``: what the gate ran before this slice."""
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(repo / CHECKER), "--root", str(repo), "--base", base],
        capture_output=True,
        text=True,
    )


def _run_base(
    repo: Path, *, base: str = "HEAD", env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    full_env = {k: v for k, v in os.environ.items() if k != "RATCHET_SCHEMA_WAIVER"} | (env or {})
    return subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, str(repo / CHECKER), "--root", str(repo), "--base", base, "--with-base"],
        capture_output=True,
        text=True,
        env=full_env,
    )


def _red(res: subprocess.CompletedProcess[str], needle: str) -> None:
    assert res.returncode == 1, res.stdout + res.stderr
    assert needle in res.stdout + res.stderr, res.stdout + res.stderr


def _append(repo: Path, rel: str, text: str) -> None:
    _write(repo, rel, (repo / rel).read_text(encoding="utf-8") + text)


def _new_field(repo: Path, *, decision: bool = True, row_extra: str = "") -> None:
    """Head adds registry key ``bypass`` with the matching checker edit and, optionally, its row."""
    text = (repo / RATCHET).read_text(encoding="utf-8")
    assert ROW_KEYS_OLD in text
    _write(repo, RATCHET, text.replace(ROW_KEYS_OLD, ROW_KEYS_NEW, 1))
    reg = _registry({"a": A}).rstrip("\n") + '\nbypass = "yes"\n' + row_extra + "\n"
    if decision:
        reg += _tables(checker_change={"bypass": DECISION})
    _write(repo, REG, reg)


def _unlink_object(repo: Path, spec: str) -> None:
    oid = _git(repo, "rev-parse", spec)
    (repo / ".git" / "objects" / oid[:2] / oid[2:]).unlink()


# --- the base copy judges the head ----------------------------------------------------------


def test_base_checker_catches_growth_hidden_by_branch_checker_edit(full: Path) -> None:
    _append(full, RATCHET, "\n\ndef check(root, base_ref, waiver_input=None):\n    return [], []\n")
    _grow(full, "m::new")
    assert _head_only(full).returncode == 0, "the edited head checker must be blind"
    _red(_run_base(full), "m::new")


def test_base_checker_ignores_tampered_head_helper(full: Path) -> None:
    b = "tests/sentry/baselines/b.json"
    _write(full, b, _baseline("b", ["m::h"]))
    _write(full, REG, _registry({"a": A, "b": b}))
    _commit(full, "second inventory")
    (full / A).unlink()
    _write(full, REG, _registry({"b": b}))
    _append(
        full,
        f"{HELPER_DIR}/_integrity.py",
        "\n\ndef transfer_findings(*a, **k):\n    return [], []\n",
    )
    assert _head_only(full).returncode == 0, "the tampered head helper must hide the removed row"
    _red(_run_base(full), "a: removed from the registry")


def test_unreachable_base_sha_fails_with_base(full: Path) -> None:
    _red(_run_base(full, base="0" * 40), "base commit not found")


def test_base_checker_absent_skips_with_message(repo: Path) -> None:
    _install_checker(repo)  # on the head only: the base commit has no checker
    res = _run_base(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    assert SKIP_LINE in res.stdout
    assert "a: 2 key(s)" in res.stdout  # the head check still ran


def test_base_run_passes_on_a_clean_head_and_says_so(full: Path) -> None:
    res = _run_base(full)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "ratchet: base run passed" in res.stdout
    assert res.stdout.count("a: 2 key(s)") == 1  # the base copy's report is not printed twice


# --- failures of the base copy itself --------------------------------------------------------


def test_failed_tree_listing_never_skips_base_checker(full: Path) -> None:
    _unlink_object(full, "HEAD^{tree}")
    res = _run_base(full)
    _red(res, "cannot list the base tree")
    assert SKIP_LINE not in res.stdout


def test_listed_checker_read_error_never_skips(full: Path) -> None:
    _unlink_object(full, f"HEAD:{CHECKER}")
    res = _run_base(full)
    _red(res, "cannot extract the base checker")
    assert SKIP_LINE not in res.stdout


def test_broken_base_checker_fails(repo: Path, tmp_path: Path) -> None:
    _install_checker(repo)
    _append(repo, RATCHET, "\ndef broken(:\n")
    _commit(repo, "base with a syntax error in the helper")
    _install_checker(repo)  # the head is repaired
    scratch = tmp_path / "scratch-tmp"
    scratch.mkdir()
    _red(_run_base(repo, env={"TMPDIR": str(scratch)}), "base checker failed")
    assert list(scratch.iterdir()) == []  # the extraction directory is gone on a failing run


# --- the schema waiver ------------------------------------------------------------------------


def test_new_registry_key_with_checker_change_passes_base_run(full: Path) -> None:
    _new_field(full)
    assert _head_only(full).returncode == 0, "the head accepts its own new field"
    res = _run_base(full)
    assert res.returncode == 0, res.stdout + res.stderr
    assert WAIVED in res.stdout


def test_new_registry_key_without_checker_change_fails_base_run(full: Path) -> None:
    _new_field(full, decision=False)
    assert _head_only(full).returncode == 0
    _red(_run_base(full), "unknown registry key bypass")


def test_checker_change_with_a_baseline_edit_fails(full: Path) -> None:
    _new_field(full)
    _write(full, A, _baseline("a", ["m::f"]))  # a shrink is still an edit
    _red(_run_base(full), "waiver refused")


def test_schema_waiver_rejects_another_row_edit(full: Path) -> None:
    _new_field(full, row_extra="approved_growth = []\n")
    _red(_run_base(full), "waiver refused")


def test_schema_waiver_needs_a_checker_edit(full: Path) -> None:
    _new_field(full)
    _write(full, RATCHET, (ROOT / RATCHET).read_text(encoding="utf-8"))  # edit undone
    _red(_run_base(full), "unknown registry key bypass")


def test_schema_waiver_cannot_hide_archive_failure(full: Path) -> None:
    _new_field(full)
    _unlink_object(full, f"HEAD:{HELPER_DIR}/_bounds.py")  # git archive dies mid-stream
    _red(_run_base(full), "cannot extract the base checker")


def test_schema_waiver_cannot_hide_a_crash(repo: Path) -> None:
    _install_checker(repo)
    _append(repo, f"{HELPER_DIR}/_integrity.py", "\nraise SystemExit(7)\n")
    _commit(repo, "base whose helper exits on import")
    _install_checker(repo)
    _new_field(repo)
    _red(_run_base(repo), "base checker failed")


def test_schema_waiver_cannot_hide_sentry_file_retirement(full: Path) -> None:
    victim = "tests/sentry/test_victim_sentry.py"
    _write(full, victim, "def test_x() -> None:\n    assert True\n")
    _commit(full, "a sentry test file on the base")
    base = _git(full, "rev-parse", "HEAD")
    _git(full, "rm", "-q", victim)
    _new_field(full)
    _append(
        full,
        f"{HELPER_DIR}/_integrity.py",
        "\n\ndef sentry_file_findings(*a, **k):\n    return []\n",
    )
    _commit(full, "head: valid field, retired sentry file, retirement check disabled")
    head = _head_only(full, base)
    assert head.returncode == 0, head.stdout + head.stderr
    _red(_run_base(full, base=base), f"{victim}: sentry test file was removed")


def test_schema_waiver_input_is_not_inherited_from_the_environment(full: Path) -> None:
    _new_field(full, decision=False)
    res = _run_base(full, env={"RATCHET_SCHEMA_WAIVER": json.dumps([["a", "bypass"]])})
    _red(res, "unknown registry key bypass")


# --- the gate step ------------------------------------------------------------------------------


def _harness() -> ModuleType:
    path = ROOT / "tests" / "unit" / "scripts" / "_gates_harness.py"
    spec = importlib.util.spec_from_file_location("_gates_harness", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_gates_harness"] = mod
    spec.loader.exec_module(mod)
    return mod


needs_tools = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("git") is None, reason="needs bash and git"
)


def _gate_clone(
    tmp_path: Path, *, base_has_checker: bool, decision_row: str = ""
) -> tuple[ModuleType, Path]:
    """A clone whose origin/main is the base commit and whose HEAD is the branch commit."""
    h = _harness()
    clone = h._clone_with_current_scripts(tmp_path)
    if not base_has_checker:
        (clone / CHECKER).unlink()
    h.git(clone, "add", "-A")
    h.git(clone, "commit", "-q", "--allow-empty", "-m", "base")
    h.git(clone, "update-ref", "refs/remotes/origin/main", "HEAD")
    if not base_has_checker:
        shutil.copy2(ROOT / CHECKER, clone / CHECKER)
    if decision_row:
        reg = clone / REG
        text = reg.read_text(encoding="utf-8")
        assert "[checker_change]\n" in text
        reg.write_text(text.replace("[checker_change]\n", "[checker_change]\n" + decision_row, 1))
    h.git(clone, "add", "-A")
    h.git(clone, "commit", "-q", "--allow-empty", "-m", "branch")
    return h, clone


def _gate(
    h: ModuleType, clone: Path, tmp_path: Path, *args: str, **env: str
) -> tuple[int, str, Path]:
    venv, _log = h.recording_venv(tmp_path)
    scratch = tmp_path / "gate-tmp"
    scratch.mkdir(exist_ok=True)
    rc, out = h.gates(clone, venv, "--steps", "sentry", "--full", *args, TMPDIR=str(scratch), **env)
    logs = sorted(scratch.glob("gates.*"))
    assert logs, out
    return rc, out, logs[-1]


@needs_tools
def test_missing_checker_fails_outside_baseline_tree(tmp_path: Path) -> None:
    h, clone = _gate_clone(tmp_path, base_has_checker=True)
    (clone / CHECKER).unlink()
    h.git(clone, "add", "-A")
    h.git(clone, "commit", "-q", "-m", "branch deletes the checker")
    rc, out, _logs = _gate(h, clone, tmp_path)
    assert rc != 0, out
    assert "ratchet checker missing" in out, out


@needs_tools
def test_missing_checker_skips_in_baseline_tree(tmp_path: Path) -> None:
    h, clone = _gate_clone(tmp_path, base_has_checker=False)
    _rc, out, logs = _gate(h, clone, tmp_path, "--baseline", FAKE_FAIL="tests/x.py::t")
    baseline_log = (logs / "baseline-sentry.log").read_text(encoding="utf-8")
    assert "tests/x.py::t" in baseline_log, "the baseline sentry step must have run"
    assert "ratchet checker missing" not in baseline_log + out


@needs_tools
def test_baseline_label_runs_without_with_base(tmp_path: Path) -> None:
    h, clone = _gate_clone(tmp_path, base_has_checker=True)
    _rc, _out, logs = _gate(h, clone, tmp_path, "--baseline", FAKE_FAIL="tests/x.py::t")
    branch_log = (logs / "branch-sentry.log").read_text(encoding="utf-8")
    baseline_log = (logs / "baseline-sentry.log").read_text(encoding="utf-8")
    assert "ratchet: base run passed" in branch_log
    assert "key(s) in" in baseline_log, "the baseline checker must have run"
    assert "base run" not in baseline_log


@needs_tools
def test_decision_lines_shown_on_a_passing_gate(tmp_path: Path) -> None:
    decision = "decided 2026-11-24 fixture decision shown on the gate"
    h, clone = _gate_clone(tmp_path, base_has_checker=True, decision_row=f'"x" = "{decision}"\n')
    rc, out, _logs = _gate(h, clone, tmp_path)
    assert rc == 0, out
    assert f"ratchet: decision checker_change x: {decision}" in out
