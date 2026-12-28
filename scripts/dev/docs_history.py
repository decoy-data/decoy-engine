#!/usr/bin/env python3
"""Build `docs/history.md`, the index of the old plans, records and archive files.

Usage:
  docs_history.py --ref REF [--write] [--skip REGEX]   print or write the index made from REF
  docs_history.py --dangling                           list the cited paths that lead nowhere

REF is the tag `docs-history-2026-12`. Until the tag exists, give the commit of `origin/main`
that the tag will point to. The first three columns come from git and from the tree. The last
column is the only hand-written part: `scripts/dev/docs_history_notes.toml`, one line per path,
for a path whose decision or reason stands somewhere else now.

`--skip` leaves out a path or title that the regex matches. The index prints how many it left out.

The second command is the check behind `tests/sentry/release/test_docs_history_index.py`. A path
under a history folder that code, tests or live docs name must exist, be the start of an existing
path, or be listed in the index.
"""

from __future__ import annotations

import argparse
import posixpath
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

HISTORY_DIRS = ("docs/plans/", "docs/records/", "docs/archive/", "docs/quality/mutation-ledgers/")
INDEX = "docs/history.md"
NOTES = "scripts/dev/docs_history_notes.toml"
TAG = "docs-history-2026-12"
CITED = r"docs/(plans|records|archive|quality/mutation-ledgers)/[A-Za-z0-9._/*-]*[A-Za-z0-9_*/]"  # git grep -E syntax
ROW = re.compile(r"^\| `([^`]+)` \|")
EXCLUDE = (
    ":!docs/plans",
    ":!docs/records",
    ":!docs/archive",
    ":!docs/quality/mutation-ledgers",
    f":!{INDEX}",
    ":!tests/sentry/baselines/docs-dead-paths.json",
    ":!tests/sentry/release/test_docs_history_index.py",
    ":!tests/unit/release/test_docs_growth_check.py",
    ":!tests/unit/scripts/test_docs_growth_check.py",
    ":!scripts/dev/check_docs_growth.py",
    ":!scripts/dev/docs_history.py",
    ":!tests/unit/release/test_hygiene_check.py",
    ":!packaging_tools/staged_licences",
)


def _run(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed git executable, literal arguments
        ["git", "-C", str(root), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=check,
    )


def _git(root: Path, *args: str) -> str:
    return _run(root, *args).stdout


def _title(root: Path, ref: str, path: str) -> str:
    if not path.endswith(".md"):
        return f"data file ({Path(path).suffix.lstrip('.') or 'no extension'})"
    done = _run(root, "show", f"{ref}:{path}", check=False)
    for line in done.stdout.splitlines():
        if line.startswith("# "):
            return line[2:].strip().replace("|", "/")[:100]
    return Path(path).stem


LINK = re.compile(r"\]\(([^)#\s]+)")


def _relative_links(root: Path) -> list[str]:
    """History paths that a Markdown page names with a relative link such as `../plans/a.md`."""
    done = _run(
        root,
        "grep",
        "-I",
        "-l",
        "-E",
        r"\]\([^)]*(plans|records|archive)/",
        "--",
        "*.md",
        *EXCLUDE,
        check=False,
    )
    found = []
    for rel in done.stdout.split():
        base = posixpath.dirname(rel)
        for target in LINK.findall((root / rel).read_text(encoding="utf-8", errors="replace")):
            if "://" in target or target.startswith(("/", "mailto:")):
                continue
            joined = posixpath.normpath(posixpath.join(base, target))
            if joined.startswith(HISTORY_DIRS) or joined + "/" in HISTORY_DIRS:
                found.append(joined)
    return found


def citations(root: Path) -> Counter[str]:
    """Count the history paths that tracked files outside the history folders name."""
    done = _run(root, "grep", "-I", "-h", "-o", "-E", CITED, "--", ".", *EXCLUDE, check=False)
    return Counter(done.stdout.split()) + Counter(_relative_links(root))


def read_notes(root: Path) -> dict[str, str]:
    path = root / NOTES
    if not path.is_file():
        return {}
    return {k: str(v) for k, v in tomllib.loads(path.read_text(encoding="utf-8")).items()}


def build(root: Path, ref: str, skip: str | None = None) -> str:
    names = _git(root, "ls-tree", "-r", "--name-only", ref, "--", *HISTORY_DIRS).splitlines()
    cited = citations(root)
    notes = read_notes(root)
    skip_re = re.compile(skip, re.IGNORECASE) if skip else None
    rows, skipped = [], 0
    for path in sorted(names):
        title = _title(root, ref, path)
        if skip_re and (skip_re.search(path) or skip_re.search(title)):
            skipped += 1
            continue
        rows.append(f"| `{path}` | {title} | {cited.get(path, 0)} | {notes.get(path, '-')} |")
    sha = _git(root, "rev-parse", "--short", ref).strip()
    head = [
        "# History index",
        "",
        "Status: current",
        "",
        "Old plans, records and archive files are not in the main tree. They stay in git history.",
        f"The tag `{TAG}` points at the last commit that holds them. Until the tag exists, the",
        f"index stands in for it with commit `{sha}`.",
        "",
        "Read an old file:",
        "",
        "```",
        f"git show {TAG}:docs/plans/<name>.md",
        f"git ls-tree -r --name-only {TAG} docs/plans docs/records docs/archive",
        f"git grep -n WORDS {TAG} -- docs/plans docs/records docs/archive",
        "```",
        "",
        "Bring one back to read it next to the code: `git restore --source=TAG -- PATH`.",
        "",
        "A path that code, tests or docs name must be in this table, or exist. A test checks that.",
        "Do not edit the table by hand. `scripts/dev/docs_history.py` writes it. The last column",
        "comes from `scripts/dev/docs_history_notes.toml`.",
        "",
    ]
    if skipped:
        head += [
            f"{skipped} files are left out because of their names. Use `git ls-tree` for them.",
            "",
        ]
    head += [
        "| Path | What it was | Named by | Where it stands now |",
        "|---|---|---:|---|",
    ]
    return "\n".join([*head, *rows, ""])


def indexed_paths(root: Path) -> set[str]:
    path = root / INDEX
    if not path.is_file():
        return set()
    found = (ROW.match(line) for line in path.read_text(encoding="utf-8").splitlines())
    return {m.group(1) for m in found if m}


def dangling(root: Path) -> list[str]:
    """Return the cited history paths that exist nowhere and are not in the index."""
    tracked = set(_git(root, "ls-files").splitlines())
    indexed = indexed_paths(root)
    known = tracked | indexed
    lost = []
    for cite in sorted(citations(root)):
        if "*" in cite or cite.rstrip("/") in known:
            continue
        if any(p.startswith(cite) for p in known):
            continue
        lost.append(cite)
    return lost


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ref")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--skip")
    ap.add_argument("--dangling", action="store_true")
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if args.dangling:
        print("\n".join(dangling(root)))
        return 0
    if not args.ref:
        ap.error("--ref is required")
    text = build(root, args.ref, args.skip)
    if args.write:
        (root / INDEX).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
