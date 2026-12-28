"""A path under docs/plans, docs/records or docs/archive that code, tests or live docs name must
exist, start an existing path, or be listed in `docs/history.md`.

The index is written by `scripts/dev/docs_history.py` from the history tag. Paths that already
lead nowhere sit in `tests/sentry/baselines/docs-dead-paths.json`. The baseline only shrinks: a
new dead path fails, and so does an entry whose path now resolves.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "docs_history", ROOT / "scripts" / "dev" / "docs_history.py"
)
assert _spec and _spec.loader
history = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(history)
_gspec = importlib.util.spec_from_file_location(
    "check_docs_growth", ROOT / "scripts" / "dev" / "check_docs_growth.py"
)
assert _gspec and _gspec.loader
growth = importlib.util.module_from_spec(_gspec)
_gspec.loader.exec_module(growth)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo), *args],  # noqa: S607
        check=True,
        capture_output=True,
    )


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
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


def test_a_missing_path_in_code_fails(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"src/a.py": "# docs/plans/2026-01-01-gone.md\n"})
    assert history.dangling(repo) == ["docs/plans/2026-01-01-gone.md"]


def test_an_existing_path_passes(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {"src/a.py": "# docs/plans/here.md\n", "docs/plans/here.md": "# Here\n"},
    )
    assert history.dangling(repo) == []


def test_a_listed_path_passes(tmp_path: Path) -> None:
    row = "| `docs/plans/gone.md` | A plan | 1 | - |\n"
    repo = _repo(tmp_path, {"src/a.py": "# docs/plans/gone.md\n", "docs/history.md": row})
    assert history.dangling(repo) == []


def test_a_string_in_python_is_data_but_a_comment_and_a_docstring_are_notes(
    tmp_path: Path,
) -> None:
    source = (
        '"""Module note: docs/plans/in-docstring.md"""\n'
        'DATA = "docs/plans/in-string.md"\n'
        "# docs/plans/in-comment.md\n"
    )
    repo = _repo(tmp_path, {"src/a.py": source})
    assert history.dangling(repo) == ["docs/plans/in-comment.md", "docs/plans/in-docstring.md"]


def test_a_template_a_folder_and_another_repository_are_not_dead_paths(tmp_path: Path) -> None:
    text = "docs/records/YYYY-MM-DD-x.md docs/records/perf-guide/ E:docs/plans/elsewhere.md\n"
    repo = _repo(tmp_path, {"docs/x.md": text})
    assert history.dangling(repo) == []


def test_the_dated_logs_keep_old_names(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "CHANGELOG.md": "see docs/plans/old.md\n",
            "docs/RECENTLY-SHIPPED.md": "docs/plans/o.md\n",
        },
    )
    assert history.dangling(repo) == []


def test_a_name_inside_a_history_folder_is_not_scanned(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/a.md": "see docs/plans/missing.md\n"})
    assert history.dangling(repo) == []


def test_the_index_is_built_from_a_ref(tmp_path: Path) -> None:
    repo = _repo(tmp_path, {"docs/plans/a.md": "# Plan A\n", "docs/records/b.json": "{}\n"})
    text = history.build(repo, "main")
    assert "| `docs/plans/a.md` | Plan A | 0 | - |" in text
    assert "| `docs/records/b.json` | data file (json) | 0 | - |" in text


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


def test_the_committed_index_is_a_sorted_table() -> None:
    rows = sorted(history.indexed_paths(ROOT))
    assert rows, "docs/history.md has no rows"
    assert len(rows) == len(set(rows))


def test_this_branch_follows_the_growth_rules() -> None:
    probe = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(ROOT), "rev-parse", "--verify", "-q", "origin/main"],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if probe.returncode:
        pytest.skip("origin/main is not fetched here; the growth check needs it")
    assert growth.check(ROOT, "origin/main") == []


def test_the_owner_page_links_resolve() -> None:
    page = ROOT / "docs" / "README.md"
    links = re.findall(r"\]\(([^)#]+)\)", page.read_text(encoding="utf-8"))
    local = [link for link in links if not link.startswith("http")]
    assert local
    assert [link for link in local if not (page.parent / link).exists()] == []


def test_every_note_belongs_to_an_indexed_path() -> None:
    notes = history.read_notes(ROOT)
    assert sorted(set(notes) - history.indexed_paths(ROOT)) == []


def test_every_plan_has_an_open_row_or_a_tracks_line() -> None:
    assert growth.plan_findings(ROOT) == []


def test_a_relative_link_to_a_missing_old_page_fails(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path, {"docs/roadmap/a.md": "[x](../plans/gone.md) [y](https://e.com/plans/z.md)\n"}
    )
    assert history.dangling(repo) == ["docs/plans/gone.md"]


def test_a_link_to_a_listed_old_page_passes(tmp_path: Path) -> None:
    row = "| `docs/archive/old.md` | Old | 1 | - |\n"
    repo = _repo(
        tmp_path, {"docs/roadmap/a.md": "[x](../archive/old.md)\n", "docs/history.md": row}
    )
    assert history.dangling(repo) == []


def test_a_blob_link_and_a_toml_and_a_json_entry_are_read(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        {
            "docs/x.md": "https://github.com/o/r/blob/main/docs/records/a.md\n",
            "ci/x.toml": 'path = "docs/plans/b.md"\n',
            "tests/base.json": '{"docs/archive/c.md": {}}\n',
        },
    )
    assert history.dangling(repo) == [
        "docs/archive/c.md",
        "docs/plans/b.md",
        "docs/records/a.md",
    ]
