#!/usr/bin/env python3
"""Build and check `docs/history.md`, the index of the old plans, records and ledgers.

Usage:
  docs_history.py --ref REF [--write] [--skip REGEX]   print or write the index made from REF
  docs_history.py --dangling                           list the named old paths that lead nowhere
  docs_history.py --check                              compare the index with its history ref

REF is the tag `docs-history-2026-12`. Until the tag exists, give the commit of `origin/main`
that the tag will point to. The first two columns come from git and from the tree. The last
column is the only hand-written part: `scripts/dev/docs_history_notes.toml`, one line per path,
for a path whose decision or reason stands somewhere else now.

`--skip` leaves out a path or title that the regex matches. The index says how many it left out.

Two kinds of mention are read. A plain mention of an old path (a comment, a docstring, a page, a
toml or json file) must exist or be listed in the index. A clickable link (a Markdown link, or a
GitHub `blob/main` URL) must exist at that path: a link to an old file goes to the tag instead.
`--check` exits 2 when the history ref is not in the checkout, so it needs a full clone.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import posixpath
import re
import subprocess
import sys
import tokenize
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.sentry._docstrings import docstring_constants

HISTORY_DIRS = (
    "docs/plans/",
    "docs/records/",
    "docs/archive/",
    "docs/quality/mutation-ledgers/",
    "docs/backlog/",
)
INDEX = "docs/history.md"
NOTES = "scripts/dev/docs_history_notes.toml"
TAG = "docs-history-2026-12"
CITE = re.compile(
    r"docs/(?:(?:plans|records|archive|quality/mutation-ledgers)/[A-Za-z0-9._/*-]*[A-Za-z0-9_*/]"
    r"|backlog/[A-Za-z0-9._-]*[A-Za-z0-9_])"
)
ROW = re.compile(r"^\| `([^`]+)` \|")
LINK = re.compile(r"\]\(([^)#\s]+)")
# `E:docs/plans/x.md` names a file in another repository, `branch/name:docs/plans/x.md` one on a branch.
REPO_PREFIX = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9/_.-]*:$")
REVIEW_WORDS = re.compile(r"\b(BLOCKER|Round \d+)\b")
FILE_NAME = re.compile(r"\.[A-Za-z0-9]+$")
BLOB_MAIN = re.compile(r"github\.com/[^/]+/([^/]+)/blob/main/$")
SKIP_SUFFIX = (".png", ".jpg", ".gz", ".whl", ".zip", ".parquet", ".so", ".pyc", ".ico", ".woff2")
# The two dated logs keep plain mentions of old plans as they were written. Their links must resolve.
LOGS = ("CHANGELOG.md", "docs/RECENTLY-SHIPPED.md")
# Files that hold old paths as test data or as the rule itself. An old plan, an old record and the
# two logs may mention an old path as written, but their links must resolve.
EXCLUDED = (
    INDEX,
    "scripts/dev/check_docs_growth.py",
    "scripts/dev/docs_history.py",
    "tests/sentry/release/test_docs_history_index.py",
    "tests/unit/release/test_docs_growth_check.py",
    "tests/unit/scripts/test_docs_growth_check.py",
    "tests/unit/release/test_hygiene_check.py",
    "packaging_tools/staged_licences/",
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
    """The first heading of a file as written, or a name for a data file."""
    if not path.endswith(".md"):
        return f"data file ({Path(path).suffix.lstrip('.') or 'no extension'})"
    done = _run(root, "show", f"{ref}:{path}", check=False)
    for line in done.stdout.splitlines():
        if line.startswith("# "):
            return line[2:].strip().replace("|", "/")[:100]
    return Path(path).stem


def _shown(path: str, title: str) -> str:
    """The title for the public row. A verdict word or a numbered round is not text for it."""
    return Path(path).stem.replace("-", " ") if REVIEW_WORDS.search(title) else title


def notes_of(source: str, suffix: str) -> list[tuple[int, str]]:
    """The comments and docstrings of a source file, as (line, text). A string that is data is not
    a note. This is the one classifier: the history check and the growth check both use it."""
    if suffix == ".rs":
        return [
            (n, ln[ln.index("//") :]) for n, ln in enumerate(source.splitlines(), 1) if "//" in ln
        ]
    notes: list[tuple[int, str]] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type == tokenize.COMMENT:
                notes.append((tok.start[0], tok.string))
        tree = ast.parse(source)
    except (tokenize.TokenError, SyntaxError, IndentationError):
        return list(enumerate(source.splitlines(), 1))
    for const in docstring_constants(tree):
        if isinstance(const.value, str):
            notes += [(const.lineno + i, s) for i, s in enumerate(const.value.splitlines())]
    return notes


def cites_in(text: str, suffix: str, rel: str = "", repo: str = "") -> list[tuple[int, str, str]]:
    """The (line, path, kind) of every old path a file text names. kind is `link` or `mention`.

    A `blob/main` URL of another repository is not read: that repository owns the file."""
    if suffix in (".py", ".rs"):
        lines = notes_of(text, suffix)
    else:
        lines = list(enumerate(text.splitlines(), 1))
    base = posixpath.dirname(rel)
    found: list[tuple[int, str, str]] = []
    for number, line in lines:
        for m in CITE.finditer(line):
            before = line[: m.start()]
            if REPO_PREFIX.search(before):
                continue
            blob = BLOB_MAIN.search(before)
            if blob and blob.group(1) != repo:
                continue
            found.append((number, m.group(0), "link" if blob else "mention"))
        if suffix == ".md":
            for target in LINK.findall(line):
                if "://" in target or target.startswith(("/", "mailto:")):
                    continue
                joined = posixpath.normpath(posixpath.join(base, target))
                if joined.startswith(HISTORY_DIRS):
                    found.append((number, joined, "link"))
    return [c for c in found if FILE_NAME.search(c[1]) and "YYYY" not in c[1] and "*" not in c[1]]


def scan(root: Path) -> list[tuple[str, int, str, str]]:
    """Every (file, line, path, kind) where a live file names a path under a history folder."""
    found: list[tuple[str, int, str, str]] = []
    remote = _run(root, "config", "--get", "remote.origin.url", check=False).stdout.strip()
    repo = remote.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
    for rel in _git(root, "ls-files", "-z").split("\0"):
        if not rel or rel.startswith(EXCLUDED) or rel.endswith(SKIP_SUFFIX):
            continue
        path = root / rel
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        found += [
            (rel, n, p, k)
            for n, p, k in cites_in(text, Path(rel).suffix, rel, repo)
            if k == "link" or not (rel in LOGS or rel.startswith(HISTORY_DIRS))
        ]
    return found


def read_notes(root: Path) -> dict[str, str]:
    path = root / NOTES
    if not path.is_file():
        return {}
    return {k: str(v) for k, v in tomllib.loads(path.read_text(encoding="utf-8")).items()}


def _digest(path: str) -> str:
    """A short digest of a path: it names a left-out file without writing its name."""
    return hashlib.sha256(path.encode()).hexdigest()[:12]


def history_files(root: Path, ref: str) -> list[str]:
    return sorted(
        _git(root, "ls-tree", "-r", "--name-only", "-z", ref, "--", *HISTORY_DIRS).split("\0")[:-1]
    )


def build(root: Path, ref: str, skip: str | None = None) -> str:
    names = history_files(root, ref)
    notes = read_notes(root)
    skip_re = re.compile(skip, re.IGNORECASE) if skip else None
    rows, skipped = [], []
    for path in names:
        title = _title(root, ref, path)
        if skip_re and (skip_re.search(path) or skip_re.search(title)):
            skipped.append(path)
            continue
        rows.append(f"| `{path}` | {_shown(path, title)} | {notes.get(path, '-')} |")
    sha = _git(root, "rev-parse", "--short", f"{ref}^{{commit}}").strip()
    head = [
        "# History index",
        "",
        "Status: current",
        "",
        "Old plans, records and ledgers are not in the main tree. They stay in git history.",
        f"The tag `{TAG}` points at commit `{sha}`, the last commit that holds them.",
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
        "A link from a page goes to the tagged file: `blob/" + TAG + "/PATH` on GitHub.",
        "",
        "A plain mention of an old path in code, tests or docs must be in this table, or exist.",
        "A clickable link must resolve. Tests check both.",
        "Do not edit the table by hand. `scripts/dev/docs_history.py` writes it. The last column",
        "comes from `scripts/dev/docs_history_notes.toml`.",
        "",
    ]
    if skipped:
        ids = " ".join(sorted(_digest(p) for p in skipped))
        head += [
            f"{len(skipped)} files are left out because of their names. Use `git ls-tree` for them.",
            f"<!-- left out: {ids} -->",
            "",
        ]
    head += [
        "| Path | What it was | Where it stands now |",
        "|---|---|---|",
    ]
    return "\n".join([*head, *rows, ""])


def index_rows(root: Path) -> list[str]:
    """The paths of the index table, in the order they are written."""
    path = root / INDEX
    if not path.is_file():
        return []
    found = (ROW.match(line) for line in path.read_text(encoding="utf-8").splitlines())
    return [m.group(1) for m in found if m]


def indexed_paths(root: Path) -> set[str]:
    return set(index_rows(root))


def dangling(root: Path) -> list[str]:
    """Return the named old paths that lead nowhere.

    A plain mention must exist or be in the index. A link must exist at that path.
    """
    tracked = set(_git(root, "ls-files").splitlines())
    indexed = indexed_paths(root)
    lost = set()
    for _, _, path, kind in scan(root):
        if path not in tracked and (kind == "link" or path not in indexed):
            lost.add(path)
    return sorted(lost)


def index_problems(root: Path) -> list[str]:
    """Compare the committed table with the history ref named in its header."""
    rows = index_rows(root)
    problems = []
    if rows != sorted(set(rows)):
        problems.append("the table rows are not sorted and unique")
    text = (root / INDEX).read_text(encoding="utf-8") if (root / INDEX).is_file() else ""
    m = re.search(r"commit `([0-9a-f]+)`", text)
    ref = (
        TAG
        if _run(root, "rev-parse", "-q", "--verify", TAG, check=False).returncode == 0
        else (m.group(1) if m else "")
    )
    if not ref or _run(root, "cat-file", "-e", ref, check=False).returncode:
        return [
            *problems,
            "the history ref is not in this checkout: fetch the tag or the full history",
        ]
    expected = set(history_files(root, ref))
    if not set(rows) <= expected:
        problems.append("a row names a file that is not in the history ref")
    left = re.search(r"<!-- left out: ([0-9a-f ]*)-->", text)
    named = set(left.group(1).split()) if left else set()
    if {_digest(p) for p in expected - set(rows)} != named:
        problems.append(
            "the files missing from the table are not the files the table says it leaves out"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ref")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--skip")
    ap.add_argument("--dangling", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=".")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if args.dangling:
        print("\n".join(dangling(root)))
        return 0
    if args.check:
        found = [*dangling(root), *index_problems(root)]
        print("\n".join(found))
        return 2 if any("not in this checkout" in f for f in found) else (1 if found else 0)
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
