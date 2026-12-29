#!/usr/bin/env python3
"""Fail when a change makes the docs grow in a way the docs rules forbid.

Usage: check_docs_growth.py [--base REF] [--repo DIR]
  --base  default: origin/main

Tree rule, always checked: every plan in `docs/plans/` has a reason to exist. It has a
`Row: ID` or `Roadmap row: ID` line, or a `Tracks: ROW OR ISSUE` line, or it says `Status: record`
and waits for removal. If the repo has a roadmap, the row id must be the id of an open row there.
The value of a header goes on the same line. Files in `docs/plans/stubs/` are ideas and are not
checked, but stay short.

Diff rules, from the merge base of REF and HEAD:
  1. A new plan has a `Row:`, `Roadmap row:` or `Tracks:` line near the top.
  2. A new plan is not already finished: no `Status: record` header.
  3. A new plan stays under PLAN_WORDS words and a new stub under STUB_WORDS.
  4. A new record in `docs/records/` has a `Tracks:` line: the open row or issue it supports.
  5. A new Markdown file at the top of `docs/` is linked from `docs/README.md`.
  6. No new folder under `docs/`.
  7. A comment or docstring in a source tree (`src/`, `decoy-engine-native/src/`) does not name a
     new plan or record path.
Exit 0 clean, 1 on a finding, 2 when the base cannot be read (it needs the full history).
"""

from __future__ import annotations

import argparse
import posixpath
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docs_history

PLAN_WORDS = 6000
STUB_WORDS = 1000
OWNER_PAGE = "docs/README.md"
UNLISTED = ("docs/history.md", OWNER_PAGE)
ROW_LINE = re.compile(r"^(?:Roadmap row|Row):[ \t]*([A-Za-z0-9][A-Za-z0-9._-]*)", re.MULTILINE)
TRACKS_LINE = re.compile(r"^Tracks:[ \t]*\S", re.MULTILINE)
STATUS_RECORD = re.compile(r"^Status:[ \t]*record\b", re.MULTILINE | re.IGNORECASE)
SOURCE_SUFFIX = (".py", ".rs")
SOURCE_ROOTS = ("src/", "decoy-engine-native/src/")
ROADMAP_GROUPS = "docs/roadmap/groups"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(repo), *args],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip())
    return done.stdout


def open_rows(repo: Path) -> set[str] | None:
    """The ids of the rows in the roadmap group tables that are open, or None.

    A row is open unless its state starts with CLOSED or MERGED. PARTLY MERGED is open.

    A row id is the first cell. A row without a number has its id as the first word of the
    second cell. The table layout is the one `docs/roadmap/groups/*.md` use.
    """
    groups = repo / ROADMAP_GROUPS
    if not groups.is_dir():
        return None
    ids: set[str] = set()
    for page in sorted(groups.glob("*.md")):
        for line in page.read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in line.split("|")]
            if len(cells) < 6 or cells[1] == "#" or cells[1].startswith("-"):
                continue
            if cells[4].upper().startswith(("CLOSED", "MERGED")):
                continue
            first = cells[1] or (cells[2].split() or [""])[0]
            if first:
                ids.add(first)
    return ids


def _plan_reason_problems(head: str, rows: set[str] | None) -> list[str]:
    row = ROW_LINE.search(head)
    if STATUS_RECORD.search(head) or TRACKS_LINE.search(head):
        return []
    if not row:
        return ["no open row, no `Tracks:` line, not a record"]
    if rows is not None and row.group(1) not in rows:
        return [f"row {row.group(1)} is not an open row of the roadmap"]
    return []


def plan_findings(repo: Path) -> list[str]:
    """Return the plans in the tree that have no reason to exist."""
    rows = open_rows(repo)
    out = []
    for path in sorted((repo / "docs" / "plans").glob("*.md")):
        head = path.read_text(encoding="utf-8")[:2000]
        out += [
            f"{path.relative_to(repo).as_posix()}: {p}" for p in _plan_reason_problems(head, rows)
        ]
    return out


def _new_plan_findings(path: str, text: str, rows: set[str] | None) -> list[str]:
    head = text[:1500]
    out = []
    if not (ROW_LINE.search(head) or TRACKS_LINE.search(head)):
        out.append(
            f"{path}: a new plan needs a `Row: ID` or `Tracks: ROW OR ISSUE` line near the top"
        )
    elif (m := ROW_LINE.search(head)) and rows is not None and m.group(1) not in rows:
        out.append(f"{path}: row {m.group(1)} is not an open row of the roadmap")
    if STATUS_RECORD.search(head):
        out.append(f"{path}: a new plan cannot start as `Status: record`")
    if len(text.split()) > PLAN_WORDS:
        out.append(f"{path}: {len(text.split())} words; a plan stays under {PLAN_WORDS}")
    return out


def _source_cites(text: str, suffix: str) -> Counter[str]:
    return Counter(
        p
        for _, p, _ in docs_history.cites_in(text, suffix)
        if p.startswith(("docs/plans/", "docs/records/"))
    )


def check(repo: Path, base: str) -> list[str]:
    merge_base = _git(repo, "merge-base", base, "HEAD").strip()
    changes = [
        line.split("\t")
        for line in _git(
            repo, "diff", "--name-status", "--no-renames", f"{merge_base}...HEAD"
        ).splitlines()
    ]
    added = [c[1] for c in changes if c[0] == "A"]
    out: list[str] = []
    rows = open_rows(repo)
    owner = (repo / OWNER_PAGE).read_text(encoding="utf-8") if (repo / OWNER_PAGE).is_file() else ""
    base_dirs = {
        posixpath.dirname(p)
        for p in _git(repo, "ls-tree", "-r", "--name-only", merge_base, "--", "docs").splitlines()
    }
    for path in added:
        text = (
            (repo / path).read_text(encoding="utf-8", errors="replace")
            if (repo / path).is_file()
            else ""
        )
        if path.startswith("docs/plans/stubs/") and path.endswith(".md"):
            if len(text.split()) > STUB_WORDS:
                out.append(f"{path}: {len(text.split())} words; a stub stays under {STUB_WORDS}")
        elif path.startswith("docs/plans/") and path.endswith(".md"):
            out += _new_plan_findings(path, text, rows)
        if (
            path.startswith("docs/records/")
            and path.endswith(".md")
            and not TRACKS_LINE.search(text[:1500])
        ):
            out.append(f"{path}: a new record needs a `Tracks: ROW OR ISSUE` line near the top")
        parts = path.split("/")
        if len(parts) == 2 and parts[0] == "docs" and path.endswith(".md") and path not in UNLISTED:
            if f"]({parts[1]})" not in owner:
                out.append(
                    f"{path}: a new page at the top of docs/ must be linked from {OWNER_PAGE}"
                )
        if parts[0] == "docs" and len(parts) > 2 and posixpath.dirname(path) not in base_dirs:
            out.append(f"{path}: a new folder under docs/ needs a decision, not a diff")
    for status, name in ((c[0], c[1]) for c in changes):
        if (
            status not in ("A", "M")
            or not name.startswith(SOURCE_ROOTS)
            or not name.endswith(SOURCE_SUFFIX)
        ):
            continue
        suffix = Path(name).suffix
        old = _git(repo, "show", f"{merge_base}:{name}") if status == "M" else ""
        new = (repo / name).read_text(encoding="utf-8", errors="replace")
        if _source_cites(new, suffix) - _source_cites(old, suffix):
            out.append(f"{name}: a comment names a plan or record path; write the reason instead")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    try:
        findings = plan_findings(repo) + check(repo, args.base)
    except RuntimeError as exc:
        print(
            f"check_docs_growth: cannot read the diff, fetch the full history: {exc}",
            file=sys.stderr,
        )
        return 2
    for finding in findings:
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
