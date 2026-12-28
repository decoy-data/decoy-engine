"""The docs growth rules in `scripts/dev/check_docs_growth.py`, run on small scratch repos."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "check_docs_growth.py"
_spec = importlib.util.spec_from_file_location("check_docs_growth", SCRIPT)
assert _spec and _spec.loader
growth = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(growth)

GOOD_PLAN = "Status: plan\nRow: SOME-ROW\n\n# A plan\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo), *args],  # noqa: S607
        check=True,
        capture_output=True,
    )


def _commit(repo: Path, files: dict[str, str], message: str) -> None:
    for rel, text in files.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q", "-b", "main")
    _commit(
        tmp_path,
        {
            "docs/README.md": "| Install | install.md |\n",
            "docs/install.md": "x\n",
            "docs/ROADMAP.md": "| SOME-ROW | open |\n",
            "docs/plans/base.md": "x\n",
            "src/mod.py": "x = 1\n",
        },
        "docs: base",
    )
    _git(tmp_path, "checkout", "-q", "-b", "feature")
    return tmp_path


def _findings(repo: Path) -> list[str]:
    return growth.check(repo, "main")


def test_a_clean_change_passes(repo: Path) -> None:
    _commit(repo, {"docs/plans/2026-12-28-a.md": GOOD_PLAN}, "docs: add a plan")
    assert _findings(repo) == []


def test_a_new_plan_without_a_row_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/2026-12-28-a.md": "Status: plan\n\n# A\n"}, "docs: plan")
    assert any("needs a `Row: ID` or `Tracks:" in f for f in _findings(repo))


def test_a_new_plan_with_an_unknown_row_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Row: OTHER-ROW\n"}, "docs: plan")
    assert any("OTHER-ROW is not in the roadmap" in f for f in _findings(repo))


def test_a_new_plan_that_starts_as_a_record_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Status: record\nRow: SOME-ROW\n"}, "docs: plan")
    assert any("cannot start as `Status: record`" in f for f in _findings(repo))


def test_a_long_new_plan_fails(repo: Path) -> None:
    body = GOOD_PLAN + "word " * (growth.PLAN_WORDS + 1)
    _commit(repo, {"docs/plans/a.md": body}, "docs: plan")
    assert any("a plan stays under" in f for f in _findings(repo))


def test_an_edit_to_an_old_plan_is_not_checked(repo: Path) -> None:
    _commit(repo, {"docs/plans/old.md": "no header\n"}, "docs: old")
    _git(repo, "checkout", "-q", "-B", "main")
    _git(repo, "checkout", "-q", "-b", "next")
    _commit(repo, {"docs/plans/old.md": "no header, edited\n"}, "docs: edit")
    assert growth.check(repo, "main") == []


def test_a_new_top_page_must_be_named_in_the_owner_page(repo: Path) -> None:
    _commit(repo, {"docs/extra.md": "x\n"}, "docs: page")
    assert any("must be named in docs/README.md" in f for f in _findings(repo))


def test_a_named_top_page_passes(repo: Path) -> None:
    _commit(
        repo, {"docs/README.md": "| Extra | extra.md |\n", "docs/extra.md": "x\n"}, "docs: page"
    )
    assert _findings(repo) == []


def test_a_new_docs_folder_fails(repo: Path) -> None:
    _commit(repo, {"docs/newfolder/a.md": "x\n"}, "docs: folder")
    assert any("new folder under docs/" in f for f in _findings(repo))


def test_a_plan_path_in_a_src_comment_fails(repo: Path) -> None:
    _commit(repo, {"src/mod.py": "x = 1  # see docs/plans/a.md\n"}, "refactor: comment")
    assert any(f.startswith("src/") for f in _findings(repo))


def test_an_unreadable_base_exits_2(repo: Path) -> None:
    assert growth.main(["--base", "no-such-ref", "--repo", str(repo)]) == 2


def test_the_cli_exit_code_is_1_on_a_finding(repo: Path) -> None:
    _commit(repo, {"docs/extra.md": "x\n"}, "docs: page")
    assert growth.main(["--base", "main", "--repo", str(repo)]) == 1


def test_a_new_plan_with_a_tracks_line_passes(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Status: plan\nTracks: issue 12\n\n# A\n"}, "docs: plan")
    assert _findings(repo) == []


def test_a_new_record_needs_a_tracks_line(repo: Path) -> None:
    _commit(repo, {"docs/records/r.md": "# R\n"}, "docs: record")
    assert any("a new record needs a `Tracks:" in f for f in _findings(repo))
    _commit(repo, {"docs/records/s.md": "Tracks: SOME-ROW\n# S\n"}, "docs: record")
    assert not any("s.md" in f for f in _findings(repo))


def test_a_long_new_stub_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/stubs/s.md": "word " * (growth.STUB_WORDS + 1)}, "docs: stub")
    assert any("a stub stays under" in f for f in _findings(repo))


def test_the_tree_rule_names_a_plan_without_a_reason(repo: Path) -> None:
    _commit(
        repo,
        {
            "docs/plans/none.md": "Status: plan\n# No reason\n",
            "docs/plans/rec.md": "Status: record\n# Done\n",
            "docs/plans/trk.md": "Status: plan\nTracks: issue 3\n",
            "docs/plans/row.md": "Status: plan\nRoadmap row: SOME-ROW\n",
            "docs/plans/stubs/idea.md": "# Idea\n",
        },
        "docs: plans",
    )
    assert growth.plan_findings(repo) == [
        "docs/plans/base.md: no open row, no `Tracks:` line, not a record",
        "docs/plans/none.md: no open row, no `Tracks:` line, not a record",
    ]


def test_the_tree_rule_rejects_a_row_that_left_the_roadmap(repo: Path) -> None:
    _commit(repo, {"docs/plans/gone.md": "Roadmap row: CLOSED-ROW\n"}, "docs: plan")
    assert any(f.startswith("docs/plans/gone.md") for f in growth.plan_findings(repo))
