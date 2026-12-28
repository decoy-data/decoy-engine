"""Old plans, records and ledgers are behind a history tag. `docs/history.md` lists them.

A plain mention of an old path (a comment or docstring, a page, a toml or json file) must exist or
be in the index. A clickable link (a Markdown link, or a GitHub `blob/main` URL of this repository)
must exist at that path: a link to an old file goes to the tag. There is no list of known faults.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / "dev" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


history = _load("docs_history")
growth = _load("check_docs_growth")


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo), *args],  # noqa: S607
        check=True,
        capture_output=True,
    )


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    _git(tmp_path, "init", "-q", "-b", "main")
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "x")
    return tmp_path


def test_no_named_old_path_leads_nowhere() -> None:
    assert history.dangling(ROOT) == []


def test_every_plan_has_an_open_row_or_a_tracks_line() -> None:
    assert growth.plan_findings(ROOT) == []


def test_the_owner_page_links_resolve() -> None:
    page = ROOT / "docs" / "README.md"
    links = re.findall(r"\]\(([^)#]+)\)", page.read_text(encoding="utf-8"))
    local = [link for link in links if not link.startswith("http")]
    assert local
    assert [link for link in local if not (page.parent / link).exists()] == []


def test_every_note_belongs_to_an_indexed_path() -> None:
    assert sorted(set(history.read_notes(ROOT)) - history.indexed_paths(ROOT)) == []


def test_the_index_rows_are_sorted_and_unique() -> None:
    rows = history.index_rows(ROOT)
    assert rows
    assert rows == sorted(set(rows))


def test_the_index_matches_its_history_ref() -> None:
    problems = history.index_problems(ROOT)
    if any("not in this checkout" in p for p in problems):
        pytest.fail("the history ref is not in this checkout; fetch the tag or the full history")
    assert problems == []


def test_this_branch_follows_the_growth_rules() -> None:
    probe = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", "origin/main"],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if probe.returncode:
        pytest.fail("origin/main is not in this checkout; the growth check needs the full history")
    assert growth.check(ROOT, "origin/main") == []


def test_a_missing_path_in_code_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"src/a.py": "# docs/plans/2026-01-01-gone.md\n"})
    assert history.dangling(repo) == ["docs/plans/2026-01-01-gone.md"]


def test_an_existing_path_passes(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"src/a.py": "# docs/plans/here.md\n", "docs/plans/here.md": "# Here\n"})
    assert history.dangling(repo) == []


def test_a_listed_path_passes_as_a_mention_but_not_as_a_link(tmp_path: Path) -> None:
    row = "| `docs/plans/gone.md` | A plan | - |\n"
    repo = _repo(
        tmp_path,
        {
            "src/a.py": "# docs/plans/gone.md\n",
            "docs/history.md": row,
            "docs/b.md": "[x](plans/gone.md)\n",
        },
    )
    assert history.dangling(repo) == ["docs/plans/gone.md"]


def test_a_tag_url_to_a_listed_path_passes(tmp_path: Path) -> None:
    row = "| `docs/plans/gone.md` | A plan | - |\n"
    url = f"https://github.com/o/r/blob/{history.TAG}/docs/plans/gone.md"
    repo = _repo(tmp_path, {"docs/b.md": f"[x]({url})\n", "docs/history.md": row})
    assert history.dangling(repo) == []


def test_a_blob_main_url_of_this_repo_must_resolve_and_one_of_another_repo_is_not_read(
    tmp_path: Path,
) -> None:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "remote", "add", "origin", "https://github.com/o/mine.git")
    text = (
        "https://github.com/o/mine/blob/main/docs/plans/gone.md\n"
        "https://github.com/o/other/blob/main/docs/plans/elsewhere.md\n"
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/x.md").write_text(text, encoding="utf-8")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "x")
    assert history.dangling(tmp_path) == ["docs/plans/gone.md"]


def test_a_relative_link_to_a_missing_page_fails(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path, {"docs/roadmap/a.md": "[x](../plans/gone.md) [y](https://e.com/plans/z.md)\n"}
    )
    assert history.dangling(repo) == ["docs/plans/gone.md"]


def test_a_link_in_a_kept_plan_to_a_missing_page_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/keep.md": "[x](gone.md) [y](../records/r.md)\n"})
    assert history.dangling(repo) == ["docs/plans/gone.md", "docs/records/r.md"]


def test_a_python_string_is_data_but_a_comment_and_a_docstring_are_notes(tmp_path: Path) -> None:
    source = (
        '"""Module note: docs/plans/in-docstring.md"""\n'
        'DATA = "docs/plans/in-string.md"\n'
        "# docs/plans/in-comment.md\n"
    )
    repo = _repo(tmp_path, {"src/a.py": source})
    assert history.dangling(repo) == ["docs/plans/in-comment.md", "docs/plans/in-docstring.md"]


def test_a_rust_comment_is_a_note(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"src/a.rs": 'let p = "docs/plans/data.md"; // docs/plans/note.md\n'})
    assert history.dangling(repo) == ["docs/plans/note.md"]


def test_a_template_a_folder_and_another_repository_are_not_dead_paths(tmp_path: Path) -> None:
    text = (
        "docs/records/YYYY-MM-DD-x.md docs/records/perf-guide/ E:docs/plans/elsewhere.md "
        "plan/some-branch:docs/plans/on-a-branch.md\n"
    )
    repo = _repo(tmp_path, {"docs/x.md": text})
    assert history.dangling(repo) == []


def test_the_dated_logs_keep_old_mentions_but_not_old_links(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "CHANGELOG.md": "see docs/plans/old.md\n",
            "docs/RECENTLY-SHIPPED.md": "[r](records/o.md)\n",
        },
    )
    assert history.dangling(repo) == ["docs/records/o.md"]


def test_a_page_name_with_a_space_is_read(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/my page.md": "[x](plans/gone.md)\n"})
    assert history.dangling(repo) == ["docs/plans/gone.md"]


def test_the_index_is_built_from_a_ref(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/a.md": "# Plan A\n", "docs/records/b.json": "{}\n"})
    text = history.build(repo, "main")
    assert "| `docs/plans/a.md` | Plan A | - |" in text
    assert "| `docs/records/b.json` | data file (json) | - |" in text


def test_the_hand_written_column_comes_from_the_notes_file(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "docs/plans/a.md": "# Plan A\n",
            "scripts/dev/docs_history_notes.toml": '"docs/plans/a.md" = "Now in docs/x.md"\n',
        },
    )
    assert "| Now in docs/x.md |" in history.build(repo, "main")


def test_skip_leaves_files_out_and_says_so(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/keep.md": "# K\n", "docs/plans/drop-me.md": "# D\n"})
    text = history.build(repo, "main", skip="drop-me")
    assert "drop-me" not in text.replace("1 files are left out", "")
    assert "1 files are left out" in text


def _index_repo(tmp_path: Path, rows: list[str], left_out: tuple[str, ...] = ()) -> Path:
    body = "".join(f"| `{p}` | t | - |\n" for p in rows)
    ids = " ".join(sorted(history._digest(p) for p in left_out))
    note = (
        f"{len(left_out)} files are left out because of their names.\n<!-- left out: {ids} -->\n"
        if left_out
        else ""
    )
    head = "# History index\n\nindex stands in for it with commit `{sha}`.\n" + note + "\n"
    repo = _repo(
        tmp_path, {"docs/plans/a.md": "#\n", "docs/plans/b.md": "#\n", "docs/history.md": "x"}
    )
    sha = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (repo / "docs/history.md").write_text(head.format(sha=sha) + body, encoding="utf-8")
    return repo


def test_a_complete_index_has_no_problem(tmp_path: Path) -> None:
    repo = _index_repo(tmp_path, ["docs/plans/a.md", "docs/plans/b.md"])
    assert history.index_problems(repo) == []


def test_a_missing_row_is_a_problem(tmp_path: Path) -> None:
    repo = _index_repo(tmp_path, ["docs/plans/a.md"])
    assert any("missing from the table" in p for p in history.index_problems(repo))


def test_a_duplicate_or_unsorted_row_is_a_problem(tmp_path: Path) -> None:
    dup = _index_repo(tmp_path / "d", ["docs/plans/a.md", "docs/plans/a.md"])
    assert any("sorted and unique" in p for p in history.index_problems(dup))
    swapped = _index_repo(tmp_path / "s", ["docs/plans/b.md", "docs/plans/a.md"])
    assert any("sorted and unique" in p for p in history.index_problems(swapped))


def test_a_file_the_table_says_it_leaves_out_is_not_a_problem(tmp_path: Path) -> None:
    repo = _index_repo(tmp_path, ["docs/plans/a.md"], left_out=("docs/plans/b.md",))
    assert history.index_problems(repo) == []


def test_swapping_a_required_row_for_a_left_out_file_is_a_problem(tmp_path: Path) -> None:
    repo = _index_repo(tmp_path, ["docs/plans/b.md"], left_out=("docs/plans/b.md",))
    assert history.index_problems(repo) != []
    other = _index_repo(tmp_path / "o", ["docs/plans/a.md"], left_out=("docs/plans/c.md",))
    assert history.index_problems(other) != []


def test_a_review_verdict_or_round_in_a_title_is_not_published(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "docs/plans/a-guide.md": "# Fix guide: BLOCKER round (Round 3)\n",
            "docs/plans/b.md": "# Fine title\n",
        },
    )
    text = history.build(repo, "main")
    assert "BLOCKER" not in text and "Round 3" not in text
    assert "| `docs/plans/a-guide.md` | a guide | - |" in text
    assert "| `docs/plans/b.md` | Fine title | - |" in text


def test_the_header_names_the_commit_of_an_annotated_tag(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/a.md": "# A\n"})
    _git(repo, "tag", "-a", "-m", "history", history.TAG)
    commit = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    text = history.build(repo, history.TAG)
    assert f"points at commit `{commit}`" in text


def test_skip_reads_the_title_as_written_before_it_is_made_neutral(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path, {"docs/plans/a-guide.md": "# Guide BLOCKER fix\n", "docs/plans/b.md": "# B\n"}
    )
    text = history.build(repo, "main", skip="BLOCKER")
    assert "a-guide" not in text
    assert "1 files are left out" in text
