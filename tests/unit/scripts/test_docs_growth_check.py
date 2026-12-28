"""The docs growth rules in `scripts/dev/check_docs_growth.py`, run on small scratch repos."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts" / "dev"
_spec = importlib.util.spec_from_file_location(
    "check_docs_growth", SCRIPTS / "check_docs_growth.py"
)
assert _spec and _spec.loader
growth = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(growth)

GOOD_PLAN = "Status: plan\nRow: OPEN-ROW\n\n# A plan\n"
TABLE = (
    "| # | Item | Repo | State | Plan |\n|---|---|---|---|---|\n"
    "| OPEN-ROW | something open | engine | OPEN | none |\n"
    "| DONE-ROW | something done | engine | CLOSED | none |\n"
    "| 36 | shipped | engine | MERGED (#404) | none |\n"
    "| 37 | half shipped | engine | PARTLY MERGED | none |\n"
    "|  | NEW-ROW without a number | engine | OPEN | none |\n"
)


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
            "docs/README.md": "| Install | [install](install.md) |\n| Bench | [bench](benchmarks.md) |\n",
            "docs/install.md": "x\n",
            "docs/guides/a.md": "x\n",
            "docs/roadmap/groups/mask.md": TABLE,
            "docs/plans/base.md": "Tracks: OPEN-ROW\n",
            "src/mod.py": "x = 1\n",
            "decoy-engine-native/src/mod.rs": "fn main() {}\n",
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
    _commit(repo, {"docs/plans/a.md": "Status: plan\n\n# A\n"}, "docs: plan")
    assert any("needs a `Row: ID` or `Tracks:" in f for f in _findings(repo))


def test_a_row_that_is_only_named_in_a_sentence_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Row: DONE-ROW\n"}, "docs: plan")
    assert any("DONE-ROW is not an open row" in f for f in _findings(repo))


def test_a_merged_row_is_not_open_but_a_partly_merged_row_is(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Row: 36\n"}, "docs: plan")
    assert any("36 is not an open row" in f for f in _findings(repo))
    _commit(repo, {"docs/plans/b.md": "Row: 37\n"}, "docs: plan")
    assert not any("37 is not" in f for f in _findings(repo))


def test_a_row_without_a_number_is_found_by_its_first_word(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Row: NEW-ROW\n"}, "docs: plan")
    assert _findings(repo) == []


def test_an_empty_tracks_line_does_not_take_the_next_line(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Tracks:\n# A heading\n"}, "docs: plan")
    assert any("needs a `Row: ID` or `Tracks:" in f for f in _findings(repo))


def test_a_new_plan_that_starts_as_a_record_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Status: record\nRow: OPEN-ROW\n"}, "docs: plan")
    assert any("cannot start as `Status: record`" in f for f in _findings(repo))


def test_a_long_new_plan_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": GOOD_PLAN + "word " * (growth.PLAN_WORDS + 1)}, "docs: plan")
    assert any("a plan stays under" in f for f in _findings(repo))


def test_a_long_new_stub_fails(repo: Path) -> None:
    _commit(repo, {"docs/plans/stubs/s.md": "word " * (growth.STUB_WORDS + 1)}, "docs: stub")
    assert any("a stub stays under" in f for f in _findings(repo))


def test_a_new_plan_with_a_tracks_line_passes(repo: Path) -> None:
    _commit(repo, {"docs/plans/a.md": "Status: plan\nTracks: issue 12\n\n# A\n"}, "docs: plan")
    assert _findings(repo) == []


def test_a_new_record_needs_a_tracks_line(repo: Path) -> None:
    _commit(repo, {"docs/records/r.md": "# R\n"}, "docs: record")
    assert any("a new record needs a `Tracks:" in f for f in _findings(repo))
    _commit(repo, {"docs/records/s.md": "Tracks: OPEN-ROW\n# S\n"}, "docs: record")
    assert sum("a new record needs" in f for f in _findings(repo)) == 1


def test_an_edit_to_an_old_plan_is_not_checked(repo: Path) -> None:
    _commit(repo, {"docs/plans/old.md": "no header\n"}, "docs: old")
    _git(repo, "checkout", "-q", "-B", "main")
    _git(repo, "checkout", "-q", "-b", "next")
    _commit(repo, {"docs/plans/old.md": "no header, edited\n"}, "docs: edit")
    assert growth.check(repo, "main") == []


def test_a_new_top_page_must_be_linked_from_the_owner_page(repo: Path) -> None:
    _commit(repo, {"docs/extra.md": "x\n"}, "docs: page")
    assert any("must be linked from docs/README.md" in f for f in _findings(repo))


def test_a_page_whose_name_ends_like_a_listed_one_is_not_listed(repo: Path) -> None:
    _commit(repo, {"docs/marks.md": "x\n"}, "docs: page")
    assert any("docs/marks.md" in f for f in _findings(repo))


def test_a_linked_top_page_passes(repo: Path) -> None:
    _commit(repo, {"docs/README.md": "[e](extra.md)\n", "docs/extra.md": "x\n"}, "docs: page")
    assert _findings(repo) == []


def test_a_new_folder_under_docs_fails_at_any_depth(repo: Path) -> None:
    _commit(repo, {"docs/newfolder/a.md": "x\n"}, "docs: folder")
    assert any("new folder under docs/" in f for f in _findings(repo))


def test_a_new_subfolder_of_a_known_folder_fails(repo: Path) -> None:
    _commit(repo, {"docs/guides/sub/b.md": "x\n"}, "docs: folder")
    assert any("new folder under docs/" in f for f in _findings(repo))


def test_a_file_in_a_known_folder_passes(repo: Path) -> None:
    _commit(repo, {"docs/guides/b.md": "x\n"}, "docs: page")
    assert _findings(repo) == []


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("src/mod.py", "x = 1  # see docs/plans/a.md\n"),
        ("src/mod.py", '"""Module note: docs/records/a.md"""\nx = 1\n'),
        ("decoy-engine-native/src/mod.rs", "fn main() {} // docs/plans/a.md\n"),
    ],
)
def test_a_new_comment_or_docstring_naming_a_plan_fails(repo: Path, path: str, text: str) -> None:
    _commit(repo, {path: text}, "refactor: comment")
    assert any(f.startswith(path) for f in _findings(repo))


def test_a_string_that_is_data_is_not_a_comment(repo: Path) -> None:
    _commit(repo, {"src/mod.py": 'PATH = "docs/plans/a.md"\n'}, "refactor: data")
    assert _findings(repo) == []


def test_an_old_comment_that_stays_does_not_fail(repo: Path) -> None:
    _commit(repo, {"src/mod.py": "x = 1  # docs/plans/a.md\n"}, "refactor: comment")
    _git(repo, "checkout", "-q", "-B", "main")
    _git(repo, "checkout", "-q", "-b", "next")
    _commit(repo, {"src/mod.py": "x = 2  # docs/plans/a.md\n"}, "refactor: change")
    assert growth.check(repo, "main") == []


def test_the_tree_rule_names_a_plan_without_a_reason(repo: Path) -> None:
    _commit(
        repo,
        {
            "docs/plans/none.md": "Status: plan\n# No reason\n",
            "docs/plans/rec.md": "Status: record\n# Done\n",
            "docs/plans/trk.md": "Status: plan\nTracks: issue 3\n",
            "docs/plans/row.md": "Status: plan\nRoadmap row: OPEN-ROW\n",
            "docs/plans/stubs/idea.md": "# Idea\n",
        },
        "docs: plans",
    )
    assert growth.plan_findings(repo) == [
        "docs/plans/none.md: no open row, no `Tracks:` line, not a record"
    ]


def test_the_tree_rule_rejects_a_row_that_left_the_roadmap(repo: Path) -> None:
    _commit(repo, {"docs/plans/gone.md": "Roadmap row: DONE-ROW\n"}, "docs: plan")
    assert any("DONE-ROW is not an open row" in f for f in growth.plan_findings(repo))


def test_an_unreadable_base_exits_2(repo: Path) -> None:
    assert growth.main(["--base", "no-such-ref", "--repo", str(repo)]) == 2


def test_the_exit_code_is_1_on_a_finding(repo: Path) -> None:
    _commit(repo, {"docs/extra.md": "x\n"}, "docs: page")
    assert growth.main(["--base", "main", "--repo", str(repo)]) == 1
