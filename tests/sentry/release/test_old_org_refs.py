"""The old GitHub org name appears only in the listed files, exactly as often as listed.

The scan reads every file git tracks, plus untracked files that are not ignored, so uncommitted
work is seen. It counts case-insensitive hits of the old name per file, and the result must equal
`tests/sentry/baselines/old-org-refs.json`: a new file with a hit fails, a count that differs in
either direction fails, and a listed file with no hit fails. `scripts/dev/ratchet_check.py` blocks
an added file or a raised `max`. Findings name paths and counts, never the matched text.

A symlink counts by its link text, which is what git stores.

A workflow `if` cannot read a file, so each job guard of the self-hosted gate spells the trusted
login. Each guard must require `gate_tree_proof.TRUSTED_ACTOR`, the one definition, as a term of
its outermost `&&`, so no `||` can make the login optional.

The name is spelled in two pieces so this file does not hold it. The CLI repository applies the
same rule with its own list.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml
from scripts.dev import gate_tree_proof

from tests.sentry._allowlist import load_allowlist
from tests.sentry._ratchet import weak_reason

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"
GATE_WORKFLOW = "gate-selfhosted.yml"
OLD_ORG = "louis" + "keep"
_PATTERN = re.compile(OLD_ORG, re.IGNORECASE)
_GROUP = re.compile(r"\([^()]*\)")
_EQUALS = re.compile(r"\s*==\s*")


def stored_bytes(path: Path) -> bytes | None:
    """What git stores for a tracked path: a link's text, else a regular file's bytes."""
    if path.is_symlink():
        return os.fsencode(os.readlink(path))
    return path.read_bytes() if path.is_file() else None


def tracked_files(root: Path = ROOT) -> dict[str, bytes]:
    names = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.split(b"\0")
    paths = [os.fsdecode(raw) for raw in names if raw]
    stored = {path: stored_bytes(root / path) for path in paths}
    return {path: data for path, data in stored.items() if data is not None}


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


def requires_actor(guard: str, trusted: str) -> bool:
    """True when the `if` names github.actor once, as `== trusted`, in a term of its outer `&&`."""
    guard = _EQUALS.sub(" == ", guard)
    outer, groups = guard, 1
    while groups:
        outer, groups = _GROUP.subn("_", outer)
    terms = [term.strip() for term in outer.split("&&")]
    return (
        "||" not in outer
        and f"github.actor == '{trusted}'" in terms
        and guard.count("github.actor") == 1
    )


def job_guards(workflow: str) -> dict[str, str]:
    jobs = yaml.safe_load(workflow)["jobs"]
    return {name: str(job.get("if", "")) for name, job in jobs.items()}


def step_guards(workflow: str) -> dict[str, str]:
    """Every step `if` that names the actor, keyed by job and step number."""
    jobs = yaml.safe_load(workflow)["jobs"]
    return {
        f"{name} step {number}": str(step["if"])
        for name, job in jobs.items()
        for number, step in enumerate(job.get("steps") or [], start=1)
        if "github.actor" in str(step.get("if", ""))
    }


def guard_findings(guards: Mapping[str, str], trusted: str) -> list[str]:
    return [
        f"job {job}: the `if` must require github.actor to equal TRUSTED_ACTOR"
        for job, guard in sorted(guards.items())
        if not requires_actor(guard, trusted)
    ]


def test_old_org_refs_equal_the_allowlist() -> None:
    assert findings(live_counts(tracked_files()), load_allowlist("old-org-refs")) == []


def test_every_entry_has_a_reason_and_a_positive_count() -> None:
    for path, entry in load_allowlist("old-org-refs").items():
        assert not weak_reason(entry["reason"]), path
        assert type(entry.get("max")) is int and entry["max"] > 0, path


def test_every_gate_job_guard_requires_the_trusted_actor() -> None:
    guards = job_guards((WORKFLOWS / GATE_WORKFLOW).read_text(encoding="utf-8"))
    assert len(guards) == 4
    assert guard_findings(guards, gate_tree_proof.TRUSTED_ACTOR) == []


def test_other_workflows_that_test_the_actor_require_the_same_one() -> None:
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        guards = job_guards(path.read_text(encoding="utf-8"))
        named = {job: guard for job, guard in guards.items() if "github.actor" in guard}
        named |= step_guards(path.read_text(encoding="utf-8"))
        assert guard_findings(named, gate_tree_proof.TRUSTED_ACTOR) == [], path.name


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


def workflow_guard_findings(workflow: str, trusted: str) -> list[str]:
    return guard_findings(job_guards(workflow), trusted)


@pytest.mark.parametrize(
    "guard",
    [
        "github.actor == 'someone'",
        "github.event_name == 'push' || github.actor == 'trusted'",
        "github.event_name == 'push' && github.actor == 'trusted' || always()",
        "always() && (github.actor == 'trusted' || github.event_name == 'push')",
        "!(github.actor == 'trusted')",
        "github.actor == 'trusted' && 'someone' == github.actor",
        "github.event_name == 'push'",
    ],
)
def test_a_seeded_guard_that_does_not_require_the_trusted_actor_fails(guard: str) -> None:
    workflow = yaml.safe_dump({"jobs": {"gate": {"if": guard}}})
    assert workflow_guard_findings(workflow, "trusted") != []


def test_a_guard_that_requires_the_trusted_actor_passes() -> None:
    guard = "!cancelled() && (github.ref == 'x' || github.ref == 'y') && github.actor == 'trusted'"
    workflow = yaml.safe_dump({"jobs": {"gate": {"if": guard}}})
    assert workflow_guard_findings(workflow, "trusted") == []


def test_a_symlink_is_counted_by_the_link_text_git_stores(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)  # noqa: S607
    (tmp_path / "dangling").symlink_to(f"gone-{OLD_ORG}.md")
    assert live_counts(tracked_files(tmp_path)) == {"dangling": 1}


def test_a_seeded_step_guard_with_another_login_fails() -> None:
    workflow = "jobs:\n  a:\n    steps:\n      - run: x\n      - run: y\n        if: github.actor == 'other'\n"
    assert guard_findings(step_guards(workflow), "trusted") == [
        "job a step 2: the `if` must require github.actor to equal TRUSTED_ACTOR"
    ]


@pytest.mark.parametrize("guard", ["github.actor=='trusted'", "github.actor  ==  'trusted' && x"])
def test_spacing_around_the_comparison_does_not_matter(guard: str) -> None:
    assert requires_actor(guard, "trusted")
