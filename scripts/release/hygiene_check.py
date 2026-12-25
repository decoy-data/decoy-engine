"""Release hygiene check: no AI workflow path, review-history marker or owner marker on main.

    python scripts/release/hygiene_check.py tree [--write-baseline]
    python scripts/release/hygiene_check.py gitignore
    python scripts/release/hygiene_check.py archive FILE...
    python scripts/release/hygiene_check.py file PATH...
    python scripts/release/hygiene_check.py digest

The rule is `ci/hygiene.toml`; this module holds no pattern of its own. Three classes:

- A: a tracked path that matches a `paths.deny` glob.
- B: a review-history marker (agent names, verdicts, gate rounds, agent roles) in a text line.
- C: an owner marker (dated owner tags, text addressed to the owner, the owner's name or paths).

`tree` walks `git ls-files` and compares the counts with `tests/sentry/baselines/hygiene.json`.
A file with no entry must be clean, a count may fall and may never rise, and a fall must be
written back (`--write-baseline`). `archive` checks the member paths of a wheel, sdist or tar
bundle. Markers are not read from archives yet: that step comes with the last sweep.

Exit codes: 0 clean; 1 a rule failed; 2 a precondition failed (no rule file, not a repository).
A finding holds a path, a class, a marker id and a line number, never the line itself, so a CI
log carries no content. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RULES = "ci/hygiene.toml"
BASELINE = "tests/sentry/baselines/hygiene.json"
BASELINE_ID = "hygiene"
BASELINE_CREATED_IN = "RELEASE-HYGIENE-S1"
OLD_FORM_HINT = (
    "Write a dated decision as `(decided DATE)` in text and as `decided DATE <text>` "
    "in a registry row."
)
BASELINE_REASON = "existing hit when the hygiene check started; a sweep removes it and nothing adds"
PATH_MARKER = "path-deny"
GITIGNORE_MARKER = "gitignore-row"
WRITE_COMMAND = "python scripts/release/hygiene_check.py tree --write-baseline"


class RulesError(ValueError):
    """The rule file or the repository cannot be read, or the rule file breaks schema 1."""


@dataclass(frozen=True)
class Marker:
    id: str
    cls: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class Rules:
    deny: tuple[str, ...]
    markers: tuple[Marker, ...]
    data: tuple[str, ...]
    exempt: frozenset[str]

    def classes(self) -> dict[str, str]:
        """Marker id to class, for every id a finding or a baseline key can carry."""
        return {
            PATH_MARKER: "A",
            GITIGNORE_MARKER: "A",
            **{m.id: m.cls for m in self.markers},
        }


@dataclass(frozen=True, order=True)
class Finding:
    """One hit. `line` is 0 for a path or a missing ignore row; it never holds file text."""

    path: str
    line: int
    marker: str
    cls: str

    def render(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: class {self.cls} {self.marker}"


def _marker(row: dict[str, str]) -> Marker:
    if row["class"] not in ("B", "C"):
        raise KeyError("class")
    return Marker(row["id"], row["class"], re.compile(row["pattern"]))


def parse_rules(text: str) -> Rules:
    try:
        doc = tomllib.loads(text)
        if doc["schema"] != 1:
            raise RulesError("unknown rule schema")
        scan_table = doc["scan"]
        return Rules(
            deny=tuple(doc["paths"]["deny"]),
            markers=tuple(_marker(m) for m in doc["marker"]),
            data=tuple(scan_table["data"]),
            exempt=frozenset(scan_table["exempt"]),
        )
    except (KeyError, TypeError, re.error, tomllib.TOMLDecodeError) as exc:
        raise RulesError(f"rule file is not valid ({type(exc).__name__})") from None


def load_rules(root: Path) -> Rules:
    try:
        return parse_rules((root / RULES).read_text(encoding="utf-8"))
    except OSError:
        raise RulesError(f"cannot read {RULES}") from None


def digest(text: str) -> str:
    """Hash of the rule file without `scan.exempt`, the one declared difference between repos.

    Canonical JSON (sorted keys, no spaces) so the two repos hash the same bytes."""
    doc = tomllib.loads(text)
    doc.get("scan", {}).pop("exempt", None)
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# --- paths (class A) --------------------------------------------------------------------------


def glob_regex(glob: str) -> re.Pattern[str]:
    """A gitignore-style glob as a regex over a repo-relative path.

    A trailing `/` names a directory (its contents match). A pattern with no other `/` matches at
    any depth; one with a `/` is anchored at the root. `**/` spans directories, `*` and `?` stay
    inside one path part.
    """
    body = glob.rstrip("/").lstrip("/")
    anchored = "/" in body or glob.startswith("/")
    out: list[str] = []
    i = 0
    while i < len(body):
        if body.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif body[i] == "*":
            out.append("[^/]*")
            i += 1
        elif body[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(body[i]))
            i += 1
    head = "" if anchored else "(?:.*/)?"
    tail = "/.*" if glob.endswith("/") else "(?:/.*)?"
    return re.compile(head + "".join(out) + tail, re.S)


def is_denied(path: str, rules: Rules) -> bool:
    return any(glob_regex(g).fullmatch(path) for g in rules.deny)


# --- scan ---------------------------------------------------------------------------------------


def _name_only(path: str, rules: Rules) -> bool:
    """A data file outside docs/ gets the path check alone; it is judged by file name only."""
    if path.startswith("docs/"):
        return False
    base = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(base, g) for g in rules.data)


def scan(
    names: Iterable[str], read_text: Callable[[str], str | None], rules: Rules
) -> list[Finding]:
    """Findings for each repo-relative name. `read_text` returns None for a file that is binary,
    not UTF-8 or unreadable, and that file is checked by name only."""
    denied = [glob_regex(g) for g in rules.deny]
    deny_rows = frozenset(rules.deny)
    out: list[Finding] = []
    for path in sorted(set(names)):
        if path in rules.exempt:
            continue
        if any(p.fullmatch(path) for p in denied):
            out.append(Finding(path, 0, PATH_MARKER, "A"))
        text = None if _name_only(path, rules) else read_text(path)
        if text is None:
            continue
        is_ignore = path.rsplit("/", 1)[-1] == ".gitignore"
        for number, line in enumerate(split_lines(text), 1):
            if is_ignore and line in deny_rows:
                continue  # the ignore row that names a denied path is not a marker hit
            out += [
                Finding(path, number, m.id, m.cls) for m in rules.markers if m.pattern.search(line)
            ]
    return sorted(out)


def split_lines(text: str) -> list[str]:
    """The lines of a file as git and the marker patterns see them.

    Only `\\n` ends a line (so line numbers match an editor and `git`), a CRLF ending counts as
    `\\n`, leading spaces stay and trailing spaces go.
    """
    lines = text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line.rstrip(" ") for line in lines]


def missing_ignore_rows(gitignore_text: str, rules: Rules) -> list[Finding]:
    """One finding per `paths.deny` row that `.gitignore` does not hold as a whole line."""
    # Git keeps leading spaces in a pattern and drops unescaped trailing ones, so only the end is
    # trimmed: an indented row does not ignore the path.
    have = set(split_lines(gitignore_text))
    return [
        Finding(".gitignore", number, GITIGNORE_MARKER, "A")
        for number, row in enumerate(rules.deny, 1)
        if row not in have
    ]


# --- baseline (the ratchet) ---------------------------------------------------------------------


def counts(findings: Iterable[Finding]) -> dict[str, int]:
    """`<path>::<marker id>` to the number of hits."""
    out: dict[str, int] = {}
    for f in findings:
        key = f"{f.path}::{f.marker}"
        out[key] = out.get(key, 0) + 1
    return out


def _registered_parser() -> Callable[[str], Any]:
    """`parse_baseline` of the ratchet helper, loaded by path: the one strict reader of a baseline
    file (exact types, no duplicate key), shared with the registered sentry."""
    path = Path(__file__).resolve().parents[2] / "tests" / "sentry" / "_ratchet.py"
    spec = importlib.util.spec_from_file_location("_hygiene_ratchet", path)
    if spec is None or spec.loader is None:
        raise RulesError("cannot load the baseline reader")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # the helper's dataclasses look themselves up here
    spec.loader.exec_module(module)
    return module.parse_baseline


def load_baseline(text: str) -> dict[str, int]:
    """`<path>::<marker id>` to its allowed count, read by the registered strict parser.

    This check adds one rule: every entry carries a `max` that is a positive integer.
    """
    parsed = _registered_parser()(text)
    if parsed.sentry_id != BASELINE_ID:
        raise ValueError("the baseline names another sentry")
    out = {k: parsed.reasons[k].get("max") for k in parsed.keys}
    if not all(type(n) is int and n > 0 for n in out.values()):
        raise ValueError("a baseline count is not a positive integer")
    return out


def baseline_text(live: dict[str, int]) -> str:
    entries = {k: {"reason": BASELINE_REASON, "max": live[k]} for k in sorted(live)}
    doc = {"sentry_id": BASELINE_ID, "created_in": BASELINE_CREATED_IN, "entries": entries}
    return json.dumps(doc, indent=1) + "\n"


def ratchet_problems(
    findings: Sequence[Finding], baseline: dict[str, int], classes: dict[str, str]
) -> list[str]:
    """Why the tree and the baseline disagree: a new file with a hit, a count that rose, or a
    count that fell and was not written back. Empty when they are equal."""
    live = counts(findings)
    lines_of: dict[str, list[int]] = {}
    for f in findings:
        lines_of.setdefault(f"{f.path}::{f.marker}", []).append(f.line)
    out: list[str] = []
    fell = False
    for key in sorted(set(live) | set(baseline)):
        have, allowed = live.get(key, 0), baseline.get(key, 0)
        path, _, marker = key.rpartition("::")
        head = f"{path}: class {classes.get(marker, '?')} {marker}"
        if have > allowed:
            where = ",".join(str(n) for n in lines_of[key] if n) or "-"
            kind = "new hit" if key not in baseline else "count rose"
            out.append(f"{head}: {kind}, {have} found, {allowed} allowed (lines {where})")
        elif have < allowed:
            fell = True
            out.append(f"{head}: count fell to {have}, baseline holds {allowed}")
    if any(k.endswith("::owner-tag") and n > baseline.get(k, 0) for k, n in live.items()):
        out.append(OLD_FORM_HINT)
    if fell:
        out.append(f"write the fall back with: {WRITE_COMMAND}")
    return out


# --- inputs -------------------------------------------------------------------------------------


def read_utf8(root: Path) -> Callable[[str], str | None]:
    """Text of a tracked file, or None when only its name can be checked.

    None for a link, a folder or special file, a file deleted from the work tree, a file with a
    NUL byte and a file that is not UTF-8. A read error on a regular file is an error.
    """

    def read(name: str) -> str | None:
        path = root / name
        try:
            if path.is_symlink() or not path.is_file():
                return None
            data = path.read_bytes()
        except OSError:
            raise RulesError(f"cannot read {name}") from None
        if b"\0" in data:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    return read


def tracked_names(root: Path) -> list[str]:
    res = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "-C", str(root), "ls-files", "-z"],  # noqa: S607
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        raise RulesError("not a git repository")
    return [n.decode("utf-8", "surrogateescape") for n in res.stdout.split(b"\0") if n]


def read_required(root: Path, name: str) -> str:
    """A file the check cannot run without: a missing or unreadable one is an error, not empty."""
    text = read_utf8(root)(name)
    if text is None:
        raise RulesError(f"cannot read {name}")
    return text


def repo_relative(root: Path, given: str) -> str:
    """A named path as the repo-relative, `/`-separated name `git ls-files` would give it.

    A relative name is read against `root`, never against the working directory.
    """
    base = Path(os.path.normpath(root.resolve()))
    full = Path(os.path.normpath(Path(given) if Path(given).is_absolute() else base / given))
    if not full.is_relative_to(base):
        raise RulesError("a named file is outside the repository")
    if not os.path.lexists(full):
        raise RulesError("a named file does not exist")
    if full.is_dir() and not full.is_symlink():
        raise RulesError("a named path is a folder, not a file")
    return full.relative_to(base).as_posix()


def archive_names(path: Path) -> list[str]:
    """Member paths of a wheel, an sdist or a tar bundle, repo-relative for an sdist.

    A source distribution puts every member under one `<name>-<version>/` folder; that folder is
    dropped so the deny globs and the `docs/` rule see the repo path.
    """
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            return [n for n in z.namelist() if not n.endswith("/")]
    with tarfile.open(path) as t:
        # Every member that is not a folder counts, links included, and none is opened.
        members = [m.name for m in t.getmembers() if not m.isdir()]
    return [n.split("/", 1)[1] if "/" in n else n for n in members]


def _no_text(_name: str) -> None:
    return None


# --- commands -----------------------------------------------------------------------------------


def tree_findings(root: Path, rules: Rules) -> list[Finding]:
    read = read_utf8(root)
    found = scan(tracked_names(root), read, rules)
    return sorted(found + missing_ignore_rows(read_required(root, ".gitignore"), rules))


def run_tree(root: Path, write: bool) -> int:
    rules = load_rules(root)
    findings = tree_findings(root, rules)
    path = root / BASELINE
    baseline: dict[str, int] | None
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        baseline = None  # the first write; check mode refuses this below
    except (OSError, UnicodeDecodeError):
        raise RulesError(f"cannot read {BASELINE}") from None
    else:
        try:
            baseline = load_baseline(text)
        except (ValueError, KeyError, TypeError, RecursionError):
            raise RulesError(f"{BASELINE} is not a baseline file") from None
    if write:
        live = counts(findings)
        # The first write records today's hits; after that a key may only fall.
        grown = (
            [] if baseline is None else sorted(k for k, v in live.items() if v > baseline.get(k, 0))
        )
        for key in grown:
            print(f"{key.rpartition('::')[0]}: the baseline would grow; fix the tree instead")
        if grown:
            return 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(baseline_text(live), encoding="utf-8")
        print(f"wrote {BASELINE}: {len(live)} entries, {sum(live.values())} hits")
        return 0
    if baseline is None:
        raise RulesError(f"cannot read {BASELINE}")
    problems = ratchet_problems(findings, baseline, rules.classes())
    for line in problems:
        print(line)
    return 1 if problems else 0


def run_gitignore(root: Path) -> int:
    rules = load_rules(root)
    missing = missing_ignore_rows(read_required(root, ".gitignore"), rules)
    for f in missing:
        print(f"{f.path}: class A {f.marker}: deny row {f.line} is not a line of .gitignore")
    return 1 if missing else 0


def run_archive(files: Sequence[str], root: Path) -> int:
    rules = load_rules(root)
    bad = 0
    for name in files:
        for f in scan(archive_names(Path(name)), _no_text, rules):
            print(f"{Path(name).name}: {f.render()}")
            bad += 1
    return 1 if bad else 0


def run_file(paths: Sequence[str], root: Path) -> int:
    rules = load_rules(root)
    names = [repo_relative(root, p) for p in paths]
    findings = scan(names, read_utf8(root), rules)
    for f in findings:
        print(f.render())
    return 1 if findings else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hygiene_check")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    sub = parser.add_subparsers(dest="mode", required=True)
    tree = sub.add_parser("tree")
    tree.add_argument("--write-baseline", action="store_true")
    sub.add_parser("gitignore")
    sub.add_parser("digest")
    archive = sub.add_parser("archive")
    archive.add_argument("files", nargs="+")
    one = sub.add_parser("file")
    one.add_argument("paths", nargs="+")
    args = parser.parse_args(argv)
    root: Path = args.root
    try:
        if args.mode == "tree":
            return run_tree(root, args.write_baseline)
        if args.mode == "gitignore":
            return run_gitignore(root)
        if args.mode == "archive":
            return run_archive(args.files, root)
        if args.mode == "file":
            return run_file(args.paths, root)
        print(digest((root / RULES).read_text(encoding="utf-8")))
        return 0
    except RulesError as exc:
        print(f"hygiene_check: {exc}", file=sys.stderr)
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(f"hygiene_check: {type(exc).__name__}: input unreadable", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
