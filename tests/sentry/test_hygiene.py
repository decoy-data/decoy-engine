"""Release hygiene guard: the tracked tree equals its baseline, and the baseline only shrinks.

The rule is `ci/hygiene.toml`, read by `scripts/release/hygiene_check.py` (the one choke point; no
caller holds a pattern). This guard walks `git ls-files`, so a file under a dot directory is seen
where a text search of the working tree would miss it. Every count the scanner finds must equal
the entry in `baselines/hygiene.json`. A new file with a hit, a count that rose and a count that
fell without a write-back each fail here. `scripts/dev/ratchet_check.py` stops the baseline itself
from growing. The scanner's own cases are in `tests/unit/scripts/test_hygiene_check.py`.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from scripts.release import hygiene_check as hc

from tests.sentry._allowlist import load_allowlist

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "hygiene.yml"

# The hash of the rule file without `scan.exempt`. The CLI repo keeps an equal file and pins the
# same value, so a change in one repo is red until the other follows (`hygiene_check.py digest`).
PEER_DIGEST = "4bec7c03bfbbe3db1b2f75498ca850409c9486dea8943bac44b0d9e2ebdee810"


def _baseline() -> dict[str, int]:
    return {k: int(e["max"]) for k, e in load_allowlist(hc.BASELINE_ID).items()}


def test_the_tracked_tree_equals_the_baseline() -> None:
    rules = hc.load_rules(ROOT)
    findings = hc.tree_findings(ROOT, rules)
    assert hc.ratchet_problems(findings, _baseline(), rules.classes()) == []


def test_the_command_line_check_agrees_with_the_guard() -> None:
    assert hc.main(["--root", str(ROOT), "tree"]) == 0


def test_the_walk_lists_tracked_files_under_a_dot_directory() -> None:
    names = hc.tracked_names(ROOT)
    assert ".github/workflows/hygiene.yml" in names
    assert "ci/hygiene.toml" in names


def test_every_baseline_key_names_a_hit_class_of_the_rule_file() -> None:
    known = {m.id for m in hc.load_rules(ROOT).markers} | {hc.PATH_MARKER, hc.GITIGNORE_MARKER}
    assert {key.rpartition("::")[2] for key in _baseline()} <= known


def test_the_rule_file_equals_the_other_repo_outside_scan_exempt() -> None:
    text = (ROOT / hc.RULES).read_text(encoding="utf-8")
    assert hc.digest(text) == PEER_DIGEST


def test_the_workflow_runs_on_pull_requests_and_on_main_with_no_filters() -> None:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    on = doc.get("on", doc.get(True))
    assert on == {"pull_request": None, "push": {"branches": ["main"]}}
    assert doc["permissions"] == {"contents": "read"}
    assert list(doc["jobs"]) == ["hygiene"]
    job = doc["jobs"]["hygiene"]
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 10
    assert not {"if", "needs", "name"} & set(job)
    runs = [s["run"] for s in job["steps"] if "run" in s]
    assert runs == ["python scripts/release/hygiene_check.py tree"]
