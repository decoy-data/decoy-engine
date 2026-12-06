"""Cross-process determinism fingerprint gate, as a pytest (TH-3.2 MEDIUM).

Gate-topology fix. The cross-process fingerprint check historically lived ONLY
in ``scripts/test_flight.py`` (the manual runner). ``pytest testflight`` -- which
CI runs -- exercised each job in-process via ``run_job`` but never compared a
job's fingerprint computed in a DIFFERENT process against the committed golden.
That is exactly how the TH-3.2 false PASS slipped: pytest was green while the
manual script exited 1, and nobody re-ran the script.

These tests close the gap: they compute a job's fingerprint in a genuinely fresh
subprocess (with a distinct ``PYTHONHASHSEED``) and run the SAME
``check_fingerprints`` logic the script uses against ``golden_fingerprints.json``.
A cross-process determinism regression -- e.g. re-coupling the derived seed to a
per-run temp path, or a hash-seed-dependent iteration-order bug -- now fails
pytest/CI, not just the manual script.

Marked ``testflight`` so the default regression loop never collects them.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path

import pyarrow as pa
import pytest

from testflight._fingerprint import (
    DATA_SUFFIX,
    check_fingerprints,
    data_only_digest,
    fingerprint_outputs,
    load_golden,
    load_golden_data,
)
from testflight._runner import discover_jobs, run_job

pytestmark = pytest.mark.testflight

_REPO_ROOT = Path(__file__).resolve().parent.parent

# Worker snippet: run one job by name in THIS (child) process and print its
# fingerprint on a marker line so the parent can parse it unambiguously.
_WORKER = """
import sys
from pathlib import Path
root = Path(sys.argv[1])
sys.path.insert(0, str(root)); sys.path.insert(0, str(root / "src"))
from testflight._runner import discover_jobs, run_job
name = sys.argv[2]
m = [m for m in discover_jobs() if m.parent.name == name][0]
r = run_job(m)
assert r.passed, f"job {name} did not pass in the subprocess"
print("FINGERPRINT_MARKER", r.job_name, r.fingerprint)
"""


def _fingerprint_in_subprocess(job_name: str) -> str:
    """Compute ``job_name``'s fingerprint in a fresh process with a distinct
    PYTHONHASHSEED, so the value is genuinely cross-process w.r.t. the parent.
    """
    env = dict(os.environ)
    # Force a hash seed that differs from any the parent might use, so a
    # PYTHONHASHSEED-dependent ordering bug would surface as a mismatch.
    env["PYTHONHASHSEED"] = "12345"
    # S603 false positive: the command is sys.executable running our own inline
    # worker with fixed, non-user args (repo root + a job name from disk).
    proc = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _WORKER, str(_REPO_ROOT), job_name],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(_REPO_ROOT),
        timeout=600,
    )
    assert proc.returncode == 0, (
        f"subprocess fingerprint worker failed for {job_name!r} "
        f"(rc={proc.returncode}):\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "FINGERPRINT_MARKER" and parts[1] == job_name:
            return parts[2]
    raise AssertionError(
        f"no FINGERPRINT_MARKER for {job_name!r} in subprocess output:\n{proc.stdout}"
    )


def test_job_d_fingerprint_matches_golden_cross_process() -> None:
    """Job D's statistical columns are reproducible across processes.

    Regression guard for the TH-3.2 determinism bug: a snapshot_file PATH used
    to leak into the per-column seed, so the SAME config produced DIFFERENT
    output every process (fresh temp dir -> fresh path -> fresh seed). The fix
    fingerprints snapshot_file by CONTENT, so this must now match the golden
    from ANY process.
    """
    golden = load_golden()
    assert golden, (
        "golden_fingerprints.json is empty/missing; record it with "
        "'python scripts/test_flight.py --update-fingerprints' before this gate can bind."
    )
    job = "d_longitudinal_visits"
    assert job in golden, f"{job} has no committed golden fingerprint."
    current = {job: _fingerprint_in_subprocess(job)}
    problems = check_fingerprints(current, golden)
    assert not problems, "cross-process fingerprint drift:\n" + "\n".join(problems)


def test_two_fresh_processes_agree_on_job_d() -> None:
    """Two independent fresh processes produce the SAME Job D fingerprint.

    Directly asserts cross-process reproducibility without reference to the
    committed golden, so it catches a determinism regression even if the golden
    were (wrongly) re-baselined to a non-reproducible value.
    """
    a = _fingerprint_in_subprocess("d_longitudinal_visits")
    b = _fingerprint_in_subprocess("d_longitudinal_visits")
    assert a == b, f"two fresh processes disagree on Job D fingerprint: {a} != {b}"


# ---- FP-DATA-DIGEST (AT-8, AT-8b) ----


def _outputs(col: pa.Array) -> dict[str, pa.Table]:
    return {"t": pa.table({"id": pa.array([1, 2, 3][: len(col)]), "c": col})}


def test_type_only_change_moves_combined_not_data() -> None:
    """Cast an all-null column from null to string: combined moves, data does not."""
    before = _outputs(pa.array([None, None, None], type=pa.null()))
    after = _outputs(pa.array([None, None, None], type=pa.string()))
    assert fingerprint_outputs(before) != fingerprint_outputs(after)
    assert data_only_digest(before) == data_only_digest(after)


def test_double_to_int64_cast_keeps_data_digest() -> None:
    """Equal numbers, 7.0 as double and 7 as int64, share one data encoding."""
    as_float = _outputs(pa.array([7.0, None], type=pa.float64()))
    as_int = _outputs(pa.array([7, None], type=pa.int64()))
    assert fingerprint_outputs(as_float) != fingerprint_outputs(as_int)
    assert data_only_digest(as_float) == data_only_digest(as_int)


def test_non_integral_float_is_not_rounded() -> None:
    assert data_only_digest(_outputs(pa.array([2.5, None]))) != data_only_digest(
        _outputs(pa.array([2.0, None]))
    )


def test_one_cell_change_moves_both() -> None:
    before = _outputs(pa.array(["a", "b", "c"]))
    after = _outputs(pa.array(["a", "b", "x"]))
    assert fingerprint_outputs(before) != fingerprint_outputs(after)
    assert data_only_digest(before) != data_only_digest(after)


@pytest.mark.skipif(
    platform.system() != "Linux",
    reason="the stored goldens were recorded on Linux; c_hr_selfref differs on macOS arm64",
)
def test_all_six_jobs_match_stored_combined_and_data_goldens() -> None:
    """On the unchanged product the combined digest equals the golden and the
    recorded data-only digest matches, for every job."""
    golden = load_golden()
    golden_data = load_golden_data()
    manifests = discover_jobs()
    assert len(manifests) == 6
    for m in manifests:
        r = run_job(m)
        assert r.passed, f"{r.job_name} did not pass"
        assert r.fingerprint == golden[r.job_name], f"{r.job_name}: combined digest drift"
        assert r.data_digest == golden_data[r.job_name], f"{r.job_name}: data digest drift"


def test_env_var_cannot_redirect_golden_path() -> None:
    env = dict(os.environ, TESTFLIGHT_GOLDEN_PATH="/nonexistent/other.json")
    proc = subprocess.run(
        [sys.executable, "-c", "import testflight._fingerprint as f; print(f.GOLDEN_PATH)"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(_REPO_ROOT),
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert Path(proc.stdout.strip()) == _REPO_ROOT / "testflight" / "golden_fingerprints.json"


# The driver runs the REAL scripts/test_flight.py main(); only the golden path and the
# job results are injected, so no suite run is needed. argv: golden path, results JSON, flag.
_DRIVER = """
import json, runpy, sys
from pathlib import Path
root = sys.argv[1]
sys.path.insert(0, root); sys.path.insert(0, root + "/src")
import testflight._fingerprint as fp
import testflight._runner as runner
fp.GOLDEN_PATH = Path(sys.argv[2])
rows = json.loads(Path(sys.argv[3]).read_text())
runner.run_suite = lambda *a, **k: [runner.JobResult(**r) for r in rows]
sys.argv = ["test_flight.py", *sys.argv[4:]]
runpy.run_path(root + "/scripts/test_flight.py", run_name="__main__")
"""

_JOBS = ["a", "b", "c"]


def _golden() -> dict[str, str]:
    g: dict[str, str] = {}
    for i, j in enumerate(_JOBS):
        g[j] = f"{i}" * 64
        g[j + DATA_SUFFIX] = f"{i + 5}" * 64
    return g


def _rows(
    combined_shift: str = "",
    data_override: dict[str, str] | None = None,
    drop: str = "",
    fail: str = "",
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for i, j in enumerate(_JOBS):
        fresh = j != drop and j != fail
        rows.append(
            {
                "job_name": j,
                "passed": j != fail,
                "fingerprint": (f"{i}" * 64 if not combined_shift else "f" * 64) if fresh else "",
                "data_digest": ((data_override or {}).get(j, f"{i + 5}" * 64)) if fresh else "",
            }
        )
    return rows


def _run_cli(tmp_path: Path, golden: dict[str, str], rows: list[dict[str, object]], *flags: str):
    gp = tmp_path / "golden.json"
    gp.write_text(json.dumps(golden, indent=2) + "\n", encoding="utf-8")
    rp = tmp_path / "rows.json"
    rp.write_text(json.dumps(rows), encoding="utf-8")
    drv = tmp_path / "driver.py"
    drv.write_text(_DRIVER, encoding="utf-8")
    before = gp.read_bytes()
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(drv), str(_REPO_ROOT), str(gp), str(rp), *flags],
        capture_output=True,
        text=True,
        cwd=str(_REPO_ROOT),
        timeout=300,
    )
    return proc, gp, before


def test_type_only_rerecord_writes_new_combined(tmp_path: Path) -> None:
    proc, gp, _ = _run_cli(tmp_path, _golden(), _rows(combined_shift="x"), "--update-fingerprints")
    assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-1500:]
    after = json.loads(gp.read_text(encoding="utf-8"))
    old = _golden()
    for j in _JOBS:
        assert after[j] == "f" * 64  # what this run produced
        assert after[j + DATA_SUFFIX] == old[j + DATA_SUFFIX]  # data digests stayed fixed


def test_changed_cell_rerecord_fails_and_leaves_golden_untouched(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(
        tmp_path,
        _golden(),
        _rows(combined_shift="x", data_override={"b": "9" * 64}),
        "--update-fingerprints",
    )
    assert proc.returncode != 0
    assert gp.read_bytes() == before
    assert "b:" in proc.stdout


def test_failed_job_rerecord_refused_golden_untouched(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(tmp_path, _golden(), _rows(fail="b"), "--update-fingerprints")
    assert proc.returncode != 0
    assert gp.read_bytes() == before


def test_missing_job_rerecord_refused_golden_untouched(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(tmp_path, _golden(), _rows(drop="c"), "--update-fingerprints")
    assert proc.returncode != 0
    assert gp.read_bytes() == before


def test_check_fails_when_existing_job_has_no_data_key(tmp_path: Path) -> None:
    golden = _golden()
    del golden["b" + DATA_SUFFIX]
    proc, gp, before = _run_cli(tmp_path, golden, _rows())
    assert proc.returncode != 0
    assert "b:" in proc.stdout
    assert gp.read_bytes() == before


def test_first_data_digest_recording_is_explicit(tmp_path: Path) -> None:
    golden = _golden()
    del golden["b" + DATA_SUFFIX]
    proc, gp, _ = _run_cli(tmp_path, golden, _rows(), "--update-fingerprints")
    assert proc.returncode == 0, proc.stdout[-1500:]
    assert "first data-only digest recorded for b" in proc.stdout
    assert json.loads(gp.read_text(encoding="utf-8"))["b" + DATA_SUFFIX] == "6" * 64


def test_first_data_recording_refused_when_combined_moved(tmp_path: Path) -> None:
    golden = _golden()
    del golden["b" + DATA_SUFFIX]
    proc, gp, before = _run_cli(
        tmp_path, golden, _rows(combined_shift="x"), "--update-fingerprints"
    )
    assert proc.returncode == 1
    assert gp.read_bytes() == before
    assert "b:" in proc.stdout


def _accept_rows(*moved: str) -> list[dict[str, object]]:
    """Rows where each named job has moved combined and data-only digests."""
    rows = _rows()
    for r in rows:
        if r["job_name"] in moved:
            r["fingerprint"] = "e" * 64
            r["data_digest"] = "9" * 64
    return rows


def test_accepted_job_data_change_is_recorded(tmp_path: Path) -> None:
    old = _golden()
    expected = dict(old)
    expected["b"] = "e" * 64
    expected["b" + DATA_SUFFIX] = "9" * 64
    proc, gp, _ = _run_cli(
        tmp_path, old, _accept_rows("b"), "--update-fingerprints", "--accept-data-change", "b"
    )
    assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-1500:]
    # Whole map: same keys and values, only the accepted job's two digests replaced.
    assert json.loads(gp.read_text(encoding="utf-8")) == expected
    assert "accepted" in proc.stdout and "b" in proc.stdout
    assert "9" * 64 not in proc.stdout + proc.stderr
    assert "e" * 64 not in proc.stdout + proc.stderr


def test_single_job_run_with_the_write_step_is_refused(tmp_path: Path) -> None:
    for extra in ((), ("--accept-data-change", "b")):
        proc, gp, before = _run_cli(
            tmp_path, _golden(), _accept_rows("b"), "--job", "b", "--update-fingerprints", *extra
        )
        assert proc.returncode != 0
        assert "--job" in proc.stdout
        assert gp.read_bytes() == before


def test_other_job_data_change_still_refused(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(
        tmp_path,
        _golden(),
        _accept_rows("a", "b"),
        "--update-fingerprints",
        "--accept-data-change",
        "a",
    )
    assert proc.returncode != 0
    assert gp.read_bytes() == before
    assert "b:" in proc.stdout


def test_unknown_accepted_job_is_refused(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(
        tmp_path,
        _golden(),
        _accept_rows("b"),
        "--update-fingerprints",
        "--accept-data-change",
        "typo",
    )
    assert proc.returncode != 0
    assert gp.read_bytes() == before
    assert "typo" in proc.stdout


def test_accepted_job_without_a_change_is_refused(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(
        tmp_path,
        _golden(),
        _accept_rows("b"),
        "--update-fingerprints",
        "--accept-data-change",
        "c",
    )
    assert proc.returncode != 0
    assert gp.read_bytes() == before
    assert "c:" in proc.stdout


def test_accept_needs_the_write_step(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(tmp_path, _golden(), _accept_rows("b"), "--accept-data-change", "b")
    assert proc.returncode != 0
    assert gp.read_bytes() == before
    assert "--update-fingerprints" in proc.stdout


def test_accept_leaves_other_jobs_combined_fingerprint_alone(tmp_path: Path) -> None:
    old = _golden()
    rows = _accept_rows("b")
    for r in rows:
        if r["job_name"] == "a":
            r["fingerprint"] = "d" * 64  # a: schema-only change, data digest unchanged
    expected = dict(old)
    expected["b"] = "e" * 64
    expected["b" + DATA_SUFFIX] = "9" * 64
    proc, gp, _ = _run_cli(
        tmp_path, old, rows, "--update-fingerprints", "--accept-data-change", "b"
    )
    assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-1500:]
    assert json.loads(gp.read_text(encoding="utf-8")) == expected


def test_accept_refuses_a_new_job(tmp_path: Path) -> None:
    rows = _accept_rows("b")
    rows.append({"job_name": "d", "passed": True, "fingerprint": "d" * 64, "data_digest": "c" * 64})
    proc, gp, before = _run_cli(
        tmp_path, _golden(), rows, "--update-fingerprints", "--accept-data-change", "b"
    )
    assert proc.returncode == 1
    assert gp.read_bytes() == before
    assert "d:" in proc.stdout


def test_empty_job_with_the_write_step_is_refused(tmp_path: Path) -> None:
    proc, gp, before = _run_cli(
        tmp_path, _golden(), _rows(combined_shift="x"), "--job", "", "--update-fingerprints"
    )
    assert proc.returncode == 1
    assert gp.read_bytes() == before
