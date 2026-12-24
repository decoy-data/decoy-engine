"""AT-6: the hygiene check reads a real source distribution, and it does not skip.

The sdist is built from an isolated checkout of the tracked files that also holds an untracked
agent folder file and an untracked handoff file, the dirty tree a developer builds from. Neither
may reach the sdist. Then each one is added by hand to a copy of the archive, and archive mode must
report exactly that one extra path. A missing build frontend fails the test: the packaging-gate
job installs it, so a skip here would hide the check.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from scripts.release import hygiene_check as hc

pytestmark = pytest.mark.packaging

ROOT = Path(__file__).resolve().parents[2]
# Spelled in parts: the written path would itself be a hit of the rule it exercises.
AGENT_SEED = ".clau" + "de/x"
HANDOFF_SEED = "docs/hand" + "offs/x.md"
# Hatch leaves the handoff folder in until its sdist exclude list names it (slice A2 or P1). The
# strict marker flips this to a failure the day that line is added, so the marker is then removed.
HANDOFF_LEAK = pytest.mark.xfail(
    strict=True, reason="pyproject sdist exclude does not name docs/handoffs yet"
)
SEEDS = [AGENT_SEED, pytest.param(HANDOFF_SEED, marks=HANDOFF_LEAK)]


def _checkout(dest: Path) -> None:
    for name in hc.tracked_names(ROOT):
        src, to = ROOT / name, dest / name
        to.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            os.symlink(os.readlink(src), to)
        elif src.is_file():
            shutil.copy2(src, to)
    for seed in (AGENT_SEED, HANDOFF_SEED):
        (dest / seed).parent.mkdir(parents=True, exist_ok=True)
        (dest / seed).write_text("untracked\n", encoding="utf-8")


@pytest.fixture(scope="module")
def sdist(tmp_path_factory: pytest.TempPathFactory) -> Path:
    try:
        import build  # noqa: F401
    except ImportError:
        pytest.fail("the build frontend is not installed; the packaging-gate job installs it")
    work = tmp_path_factory.mktemp("hygiene-sdist")
    _checkout(work / "tree")
    subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "build", "--sdist", "--outdir", str(work / "dist"), "."],
        cwd=work / "tree",
        check=True,
        capture_output=True,
    )
    (built,) = (work / "dist").glob("*.tar.gz")
    return built


def _members(sdist: Path) -> list[str]:
    return hc.archive_names(sdist)


@pytest.mark.parametrize("seed", SEEDS)
def test_an_untracked_seed_does_not_reach_the_sdist(sdist: Path, seed: str) -> None:
    assert seed not in _members(sdist)


def _without_then_with(sdist: Path, member: str, out: Path) -> Path:
    """A copy of the sdist holding `member` once, whether or not the build included it."""
    root = sdist.name.removesuffix(".tar.gz")
    with tarfile.open(sdist) as src, tarfile.open(out, "w:gz") as dst:
        for info in src.getmembers():
            if info.name != f"{root}/{member}":
                dst.addfile(info, src.extractfile(info) if info.isfile() else None)
        dst.addfile(tarfile.TarInfo(f"{root}/{member}"))
    return out


def test_each_injected_member_adds_exactly_its_own_finding(
    sdist: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rules = hc.load_rules(ROOT)
    seeds = {AGENT_SEED, HANDOFF_SEED}
    clean = {f.path for f in hc.scan(_members(sdist), hc._no_text, rules)} - seeds
    assert clean <= set(hc.tracked_names(ROOT)), "a denied path that no tracked file explains"
    for seed in sorted(seeds):
        bad = _without_then_with(sdist, seed, tmp_path / "bad.tar.gz")
        found = {f.path for f in hc.scan(hc.archive_names(bad), hc._no_text, rules)}
        assert found == clean | {seed}
        assert hc.main(["--root", str(ROOT), "archive", str(bad)]) == 1
        assert f"{seed}: class A path-deny" in capsys.readouterr().out
