#!/usr/bin/env python3
"""Fail when a change makes the docs grow in a way the docs rules forbid.

Usage: check_docs_growth.py [--base REF] [--repo DIR]
  --base  default: origin/main

Tree rule, always checked: every plan in `docs/plans/` has a reason to exist. It has a
`Row: ID` or `Roadmap row: ID` line (if the repo has a roadmap, the id is in it, or the roadmap
names the file), or a `Tracks: ROW OR ISSUE` line, or it says `Status: record` and waits for
removal. Files in `docs/plans/stubs/` are ideas and are not checked, but stay short.

Diff rules, from the merge base of REF and HEAD:
  1. A new plan has a `Row:`, `Roadmap row:` or `Tracks:` line near the top.
  2. A new plan is not already finished: no `Status: record` header.
  3. A new plan stays under PLAN_WORDS words and a new stub under STUB_WORDS.
  4. A new record in `docs/records/` has a `Tracks:` line: the open row or issue it supports.
  5. A new Markdown file at the top of `docs/` is named in `docs/README.md`.
  6. No new folder under `docs/`, and no new `docs/plans/` or `docs/records/` path in `src/`.
Exit 0 clean, 1 on a finding, 2 when the base cannot be read.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

PLAN_WORDS = 6000
STUB_WORDS = 1000
OWNER_PAGE = "docs/README.md"
UNLISTED = ("docs/history.md", OWNER_PAGE)
ROW_LINE = re.compile(r"^(?:Roadmap row|Row):\s*([A-Za-z0-9][A-Za-z0-9._-]*)", re.MULTILINE)
TRACKS_LINE = re.compile(r"^Tracks:\s*\S", re.MULTILINE)
STATUS_RECORD = re.compile(r"^Status:\s*record\b", re.MULTILINE | re.IGNORECASE)
HISTORY_PATH = re.compile(r"docs/(?:plans|records)/")
ROADMAP_GLOBS = ("docs/roadmap/groups", "docs/ROADMAP.md")


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(repo), *args],  # noqa: S607
        capture_output=True,
        text=True,
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip())
    return done.stdout


def roadmap_text(repo: Path) -> str | None:
    """All roadmap text in the repo, or None when the repo has no roadmap."""
    parts = []
    for rel in ROADMAP_GLOBS:
        target = repo / rel
        files = sorted(target.rglob("*.md")) if target.is_dir() else [target]
        parts += [f.read_text(encoding="utf-8") for f in files if f.is_file()]
    return "\n".join(parts) if parts else None


def _new_plan_findings(path: str, text: str, roadmap: str | None) -> list[str]:
    head = text[:1500]
    out = []
    match = ROW_LINE.search(head)
    if not match and not TRACKS_LINE.search(head):
        out.append(
            f"{path}: a new plan needs a `Row: ID` or `Tracks: ROW OR ISSUE` line near the top"
        )
    elif match and roadmap is not None and match.group(1) not in roadmap:
        out.append(f"{path}: row {match.group(1)} is not in the roadmap")
    if STATUS_RECORD.search(head):
        out.append(f"{path}: a new plan cannot start as `Status: record`")
    if len(text.split()) > PLAN_WORDS:
        out.append(f"{path}: {len(text.split())} words; a plan stays under {PLAN_WORDS}")
    return out


def plan_findings(repo: Path) -> list[str]:
    """Return the plans in the tree that have no row, no `Tracks:` line and are not records."""
    roadmap = roadmap_text(repo)
    out = []
    for path in sorted((repo / "docs" / "plans").glob("*.md")):
        rel = path.relative_to(repo).as_posix()
        head = path.read_text(encoding="utf-8")[:2000]
        row = ROW_LINE.search(head)
        named = roadmap is not None and path.name in roadmap
        row_ok = bool(row) and (roadmap is None or row.group(1) in roadmap)
        if not (STATUS_RECORD.search(head) or TRACKS_LINE.search(head) or row_ok or named):
            out.append(f"{rel}: no open row, no `Tracks:` line, not a record")
    return out


def check(repo: Path, base: str) -> list[str]:
    merge_base = _git(repo, "merge-base", base, "HEAD").strip()
    added = [
        line.split("\t", 1)[1]
        for line in _git(
            repo, "diff", "--name-status", "--no-renames", f"{merge_base}...HEAD"
        ).splitlines()
        if line.startswith("A\t")
    ]
    out: list[str] = []
    roadmap = roadmap_text(repo)
    owner_page = (
        (repo / OWNER_PAGE).read_text(encoding="utf-8") if (repo / OWNER_PAGE).is_file() else ""
    )
    base_dirs = {
        "/".join(p.split("/")[:2])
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
            out += _new_plan_findings(path, text, roadmap)
        if (
            path.startswith("docs/records/")
            and path.endswith(".md")
            and not TRACKS_LINE.search(text[:1500])
        ):
            out.append(f"{path}: a new record needs a `Tracks: ROW OR ISSUE` line near the top")
        parts = path.split("/")
        if len(parts) == 2 and parts[0] == "docs" and path.endswith(".md") and path not in UNLISTED:
            if parts[1] not in owner_page:
                out.append(f"{path}: a new page at the top of docs/ must be named in {OWNER_PAGE}")
        if parts[0] == "docs" and len(parts) > 2 and "/".join(parts[:2]) not in base_dirs:
            out.append(f"{path}: a new folder under docs/ needs a decision, not a diff")
    patch = _git(repo, "diff", "-U0", "--no-renames", f"{merge_base}...HEAD", "--", "src")
    for line in patch.splitlines():
        if line.startswith("+") and not line.startswith("+++") and HISTORY_PATH.search(line):
            out.append("src/: a comment names a plan or record path; write the reason instead")
            break
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    try:
        findings = plan_findings(Path(args.repo).resolve()) + check(
            Path(args.repo).resolve(), args.base
        )
    except RuntimeError as exc:
        print(f"check_docs_growth: cannot read the diff: {exc}", file=sys.stderr)
        return 2
    for finding in findings:
        print(finding)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
