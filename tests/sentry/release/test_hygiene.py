"""Release hygiene guard: the tracked tree holds no hit of the rule.

The rule is `ci/hygiene.toml`, read by `scripts/release/hygiene_check.py` (the one choke point; no
caller holds a pattern). This guard walks `git ls-files`, so a file under a dot directory is seen
where a text search of the working tree would miss it. No file or count is excused. The scanner's
own cases are in `tests/unit/release/test_hygiene_check.py`.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from scripts.release import hygiene_check as hc

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github" / "workflows" / "hygiene.yml"

# The hash of the rule file without `scan.exempt`. The CLI repo keeps an equal file and pins the
# same value, so a change in one repo is red until the other follows (`hygiene_check.py digest`).
PEER_DIGEST = "f5532b5c15bb976e3ca256f6cbf9b65da526646897acb97a792416e0c26c79ab"


def test_the_tracked_tree_holds_no_hit() -> None:
    assert [f.render() for f in hc.tree_findings(ROOT, hc.load_rules(ROOT))] == []


def test_the_command_line_check_agrees_with_the_guard() -> None:
    assert hc.main(["--root", str(ROOT), "tree"]) == 0


def test_the_walk_lists_tracked_files_under_a_dot_directory() -> None:
    names = hc.tracked_names(ROOT)
    assert ".github/workflows/hygiene.yml" in names
    assert "ci/hygiene.toml" in names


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
