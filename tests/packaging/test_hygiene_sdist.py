"""AT-6: the hygiene check reads a real source distribution, and it does not skip.

The sdist is built from this tree. Archive mode must report exactly the denied paths that are
still tracked (a sweep removes them), and it must report one more name for each denied member
added by hand to a copy of the archive. A missing build frontend fails the test: the
packaging-gate job installs it, so a skip here would hide the check.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from scripts.release import hygiene_check as hc

pytestmark = pytest.mark.packaging

ROOT = Path(__file__).resolve().parents[2]
# Spelled in parts: the written path would itself be a hit of the rule it exercises.
INJECTED = (".clau" + "de/x", "docs/hand" + "offs/x.md")


def _build_sdist(out: Path) -> Path:
    try:
        import build  # noqa: F401
    except ImportError:
        pytest.fail("the build frontend is not installed; the packaging-gate job installs it")
    subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "build", "--sdist", "--outdir", str(out)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    (sdist,) = out.glob("*.tar.gz")
    return sdist


def _with_member(sdist: Path, member: str, out: Path) -> Path:
    root = sdist.name.removesuffix(".tar.gz")
    with tarfile.open(sdist) as src, tarfile.open(out, "w:gz") as dst:
        for info in src.getmembers():
            dst.addfile(info, src.extractfile(info) if info.isfile() else None)
        extra = tarfile.TarInfo(f"{root}/{member}")
        dst.addfile(extra)
    return out


def test_archive_mode_names_each_injected_member_and_nothing_else(tmp_path: Path) -> None:
    rules = hc.load_rules(ROOT)
    sdist = _build_sdist(tmp_path / "dist")
    clean = {f.path for f in hc.scan(hc.archive_names(sdist), hc._no_text, rules)}
    tracked = set(hc.tracked_names(ROOT))
    assert clean <= tracked, "the sdist carries a denied path that no tracked file explains"
    for name in INJECTED:
        bad = _with_member(sdist, name, tmp_path / "bad.tar.gz")
        found = {f.path for f in hc.scan(hc.archive_names(bad), hc._no_text, rules)}
        assert found == clean | {name}
        assert hc.main(["--root", str(ROOT), "archive", str(bad)]) == 1
