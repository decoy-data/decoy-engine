"""The old GitHub org name appears only in the listed files, exactly as often as listed.

The scan reads every file git tracks, plus untracked files that are not ignored, so uncommitted
work is seen. It counts case-insensitive hits of the old name per file, and the result must equal
`tests/sentry/baselines/old-org-refs.json`: a new file with a hit fails, a count that differs in
either direction fails, and a listed file with no hit fails. `scripts/dev/ratchet_check.py` blocks
an added file or a raised `max`. Findings name paths and counts, never the matched text.

A workflow `if` cannot read a file, so each job guard of the self-hosted gate spells the trusted
login. They are checked against `gate_tree_proof.TRUSTED_ACTOR`, the one definition.

The name is spelled in two pieces so this file does not hold it. The CLI repository applies the
same rule with its own list.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

import yaml
from scripts.dev import gate_tree_proof

from tests.sentry._allowlist import load_allowlist
from tests.sentry._ratchet import weak_reason

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
GATE_WORKFLOW = "gate-selfhosted.yml"
OLD_ORG = "louis" + "keep"
_PATTERN = re.compile(OLD_ORG, re.IGNORECASE)
_ACTOR_GUARD = re.compile(r"github\.actor\s*==\s*'([^']*)'")


def tracked_files(root: Path = ROOT) -> dict[str, bytes]:
    names = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.split(b"\0")
    paths = [raw.decode("utf-8", "surrogateescape") for raw in names if raw]
    return {p: (root / p).read_bytes() for p in paths if (root / p).is_file()}


def live_counts(files: Mapping[str, bytes]) -> dict[str, int]:
    hits = {p: len(_PATTERN.findall(d.decode("utf-8", "ignore"))) for p, d in files.items()}
    return {path: count for path, count in hits.items() if count}


def findings(live: Mapping[str, int], allowed: Mapping[str, Mapping[str, object]]) -> list[str]:
    out: list[str] = []
    for path, hits in sorted(live.items()):
        if path not in allowed:
            out.append(f"{path}: {hits} old-org hit(s) in a file that is not in the allowlist")
        elif allowed[path].get("max") != hits:
            out.append(f"{path}: live count {hits} differs from the allowlist count")
    for path in sorted(set(allowed) - set(live)):
        out.append(f"{path}: allowlisted but has no old-org hit; delete the entry")
    return out


def guard_logins(workflow: str) -> dict[str, list[str]]:
    """``{job: logins its `if` compares github.actor with}`` for every job of a workflow."""
    jobs = yaml.safe_load(workflow)["jobs"]
    return {name: _ACTOR_GUARD.findall(str(job.get("if", ""))) for name, job in jobs.items()}


def guard_findings(logins: Mapping[str, list[str]], trusted: str) -> list[str]:
    return [
        f"job {job}: the `if` must compare github.actor with TRUSTED_ACTOR exactly once"
        for job, found in sorted(logins.items())
        if found != [trusted]
    ]


def test_old_org_refs_equal_the_allowlist() -> None:
    assert findings(live_counts(tracked_files()), load_allowlist("old-org-refs")) == []


def test_every_entry_has_a_reason_and_a_positive_count() -> None:
    for path, entry in load_allowlist("old-org-refs").items():
        assert not weak_reason(entry["reason"]), path
        assert type(entry.get("max")) is int and entry["max"] > 0, path


def test_every_gate_job_guard_names_the_trusted_actor() -> None:
    logins = guard_logins((WORKFLOWS / GATE_WORKFLOW).read_text(encoding="utf-8"))
    assert len(logins) == 4
    assert guard_findings(logins, gate_tree_proof.TRUSTED_ACTOR) == []


def test_no_other_workflow_trusts_a_different_actor() -> None:
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        for login in _ACTOR_GUARD.findall(path.read_text(encoding="utf-8")):
            assert login == gate_tree_proof.TRUSTED_ACTOR, path.name


def test_a_seeded_new_file_with_one_hit_fails() -> None:
    allowed = {"a.md": {"max": 1}}
    live = live_counts({"a.md": f"x {OLD_ORG}".encode(), "new.md": f"{OLD_ORG.upper()}/r".encode()})
    assert findings(live, allowed) == [
        "new.md: 1 old-org hit(s) in a file that is not in the allowlist"
    ]


def test_a_seeded_extra_hit_on_the_same_line_fails() -> None:
    live = live_counts({"a.md": f"{OLD_ORG} {OLD_ORG}".encode()})
    assert findings(live, {"a.md": {"max": 1}}) == [
        "a.md: live count 2 differs from the allowlist count"
    ]


def test_a_fixed_file_must_leave_the_allowlist() -> None:
    assert findings({}, {"a.md": {"max": 1}}) == [
        "a.md: allowlisted but has no old-org hit; delete the entry"
    ]


def test_findings_carry_no_matched_text() -> None:
    live = live_counts({"n.md": f"secret-{OLD_ORG}-repo".encode()})
    assert all("secret" not in f and OLD_ORG not in f for f in findings(live, {}))


def test_a_seeded_guard_with_another_login_or_no_guard_fails() -> None:
    workflow = (
        "jobs:\n"
        "  ok:\n    if: github.actor == 'trusted'\n"
        "  other:\n    if: github.actor == 'someone'\n"
        "  unguarded:\n    runs-on: ubuntu-latest\n"
    )
    assert [f.split(":")[0] for f in guard_findings(guard_logins(workflow), "trusted")] == [
        "job other",
        "job unguarded",
    ]
