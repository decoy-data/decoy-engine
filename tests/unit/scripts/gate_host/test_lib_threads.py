"""Library thread caps for the parallel pass of scripts/dev/gates.sh (TEST-SPEED--threads).

Each xdist worker starts Polars, Rayon, Arrow and BLAS pools sized to the whole host. The gate
divides the host's threads by the workers of every slot that shares it, so the pools stop
oversubscribing the cores. The rule lives in `_gate_workers.lib_thread_env`."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[4]
DEV = REPO / "scripts" / "dev"


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, DEV / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


workers = _load("_gate_workers")


@pytest.mark.parametrize(
    ("nproc", "n_workers", "slots", "want"),
    [(26, 4, 6, "1"), (26, 4, 1, "2"), (3, 4, 6, "1"), (64, 4, 1, "2")],
)
def test_lib_thread_env_divides_by_workers_and_slots(
    nproc: int, n_workers: int, slots: int, want: str
) -> None:
    env = workers.lib_thread_env(nproc, n_workers, slots, {})
    assert set(env.values()) == {want}, env


def test_lib_thread_env_keeps_caller_value() -> None:
    env = workers.lib_thread_env(26, 4, 6, {"POLARS_MAX_THREADS": "8"})
    assert env["POLARS_MAX_THREADS"] == "8"
    assert env["RAYON_NUM_THREADS"] == "1"


def test_lib_thread_env_is_the_allowlist() -> None:
    env = workers.lib_thread_env(26, 4, 6, {"UNRELATED_NUM_THREADS": "9"})
    assert tuple(env) == workers.LIB_THREAD_KNOBS
    assert set(workers.LIB_THREAD_KNOBS) == {
        "POLARS_MAX_THREADS",
        "RAYON_NUM_THREADS",
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
    }


def _lib_env(n_workers: str, **env: str) -> subprocess.CompletedProcess[str]:
    # A test node may already export the knobs; those would count as caller-set and go unprinted.
    drop = {"GATES_HOST_SLOTS", *workers.LIB_THREAD_KNOBS}
    clean = {k: v for k, v in os.environ.items() if k not in drop}
    return subprocess.run(  # noqa: S603 -- fixed argv: this interpreter and the repo's own script
        [sys.executable, str(DEV / "_gates_report.py"), "--lib-env", n_workers],
        env=clean | env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


@pytest.mark.parametrize("bad", ["0", "x", "-2", "1.5", ""])
def test_bad_host_slots_exit_64(bad: str) -> None:
    proc = _lib_env("4", GATES_HOST_SLOTS=bad)
    assert proc.returncode == 64, proc
    assert repr(bad) in proc.stderr, proc.stderr


def test_lib_env_prints_one_line_per_knob_and_a_reason() -> None:
    proc = _lib_env("4", GATES_HOST_SLOTS="6")
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.splitlines()
    knobs = [ln for ln in lines if "=" in ln]
    assert [k.split("=")[0] for k in knobs] == list(workers.LIB_THREAD_KNOBS), lines
    assert lines[-1].startswith("reason: "), lines


def test_lib_env_for_one_worker_prints_no_knob() -> None:
    proc = _lib_env("1")
    assert proc.returncode == 0, proc.stderr
    assert not [ln for ln in proc.stdout.splitlines() if "=" in ln], proc.stdout
