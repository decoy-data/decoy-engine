"""AT-8b: the real --update-fingerprints command guards value changes.

Runs `scripts/test_flight.py --update-fingerprints` against a temporary copy of
the golden file (TESTFLIGHT_GOLDEN_PATH). A type-only change shows up as a stale
combined digest with matching data digests; a changed cell shows up as a stale
data digest. Messages carry job names only, never data values.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from testflight._fingerprint import DATA_SUFFIX, GOLDEN_PATH

pytestmark = pytest.mark.testflight

_REPO_ROOT = Path(__file__).resolve().parent.parent
_JOB = "a_healthcare_claims"


def _run_update(golden: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["TESTFLIGHT_GOLDEN_PATH"] = str(golden)
    return subprocess.run(  # noqa: S603
        [sys.executable, str(_REPO_ROOT / "scripts" / "test_flight.py"), "--update-fingerprints"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(_REPO_ROOT),
        timeout=1800,
    )


def _copy_golden(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    stored = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert sum(k.endswith(DATA_SUFFIX) for k in stored) == 6, "6 data digests must be recorded"
    path = tmp_path / "golden.json"
    path.write_bytes(GOLDEN_PATH.read_bytes())
    return path, stored


def test_type_only_rerecord_writes_new_combined(tmp_path: Path) -> None:
    path, stored = _copy_golden(tmp_path)
    stale = dict(stored)
    stale[_JOB] = "0" * 64  # combined moved (type-only), data digests untouched
    path.write_text(json.dumps(stale, indent=2) + "\n", encoding="utf-8")
    proc = _run_update(path)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert json.loads(path.read_text(encoding="utf-8")) == stored


def test_changed_cell_rerecord_fails_and_leaves_golden_untouched(tmp_path: Path) -> None:
    path, stored = _copy_golden(tmp_path)
    changed = dict(stored)
    changed[_JOB + DATA_SUFFIX] = "0" * 64  # a changed cell moves the data digest
    path.write_text(json.dumps(changed, indent=2) + "\n", encoding="utf-8")
    before = path.read_bytes()
    proc = _run_update(path)
    assert proc.returncode != 0
    assert path.read_bytes() == before
    assert _JOB in proc.stdout
