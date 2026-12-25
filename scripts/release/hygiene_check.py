"""Release hygiene check: no AI workflow path, review-history marker or owner marker on main.

    python scripts/release/hygiene_check.py tree
    python scripts/release/hygiene_check.py gitignore
    python scripts/release/hygiene_check.py archive FILE...
    python scripts/release/hygiene_check.py file PATH...
    python scripts/release/hygiene_check.py digest

The rule is `ci/hygiene.toml`; this module holds no pattern of its own. Three classes:

- A: a tracked path that matches a `paths.deny` glob.
- B: a review-history marker (agent names, verdicts, gate rounds, agent roles) in a text line.
- C: an owner marker (dated owner tags, text addressed to the owner, the owner's name or paths).

`tree` walks `git ls-files`; any hit fails. `archive` checks the member paths of a wheel or sdist and
reads the markers from the text of every member: each one is a file this repo ships.

Exit codes: 0 clean; 1 a rule failed; 2 a precondition failed (no rule file, not a repository).
A finding holds a path, a class, a marker id and a line number, never the line itself, so a CI
log carries no content. Standard library only.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath

RULES = "ci/hygiene.toml"
OLD_FORM_HINT = (
    "Write a dated decision as `(decided DATE)` in text and as `decided DATE <text>` "
    "in a registry row."
)
PATH_MARKER = "path-deny"
GITIGNORE_MARKER = "gitignore-row"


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


# --- inputs -------------------------------------------------------------------------------------


def decode(data: bytes) -> str | None:
    """The text of `data`, or None for a binary file or a file that is not UTF-8."""
    if b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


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
        return decode(data)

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


def _tar_bytes(tar: tarfile.TarFile, member: tarfile.TarInfo) -> bytes | None:
    """The bytes of a regular file or a hard link; None for any other member."""
    if not (member.isreg() or member.islnk()):
        return None
    try:
        handle = tar.extractfile(member)
    except KeyError:  # a hard link to a member the archive does not hold
        return None
    return None if handle is None else handle.read()


def walk_archive(path: Path) -> Iterator[tuple[str, Callable[[], bytes | None]]]:
    """`(name, read)` for each member of a wheel or an sdist. A folder's name ends in `/`.

    Links count and are not followed. `read` works only while the walk is on that member. A source
    distribution puts every member under one `<name>-<version>/` folder; that folder is dropped so
    the deny globs and the `docs/` rule see the repo path.
    """
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                yield info.filename, partial(z.read, info)
        return
    with tarfile.open(path) as t:
        for member in t.getmembers():
            parts = PurePosixPath(member.name).parts  # drops any `./`
            name = "/".join(parts[1:] if len(parts) > 1 else parts)
            yield name + "/" * member.isdir(), partial(_tar_bytes, t, member)


def archive_names(path: Path) -> list[str]:
    """The paths of an archive's members that are not folders."""
    return [name for name, _ in walk_archive(path) if not name.endswith("/")]


def _member_text(read: Callable[[], bytes | None], _name: str) -> str | None:
    data = read()
    return None if data is None else decode(data)


def archive_findings(path: Path, rules: Rules) -> list[Finding]:
    """The path check and the markers over every member of one archive."""
    return [
        finding
        for name, read in walk_archive(path)
        for finding in scan([name], partial(_member_text, read), rules)
    ]


# --- commands -----------------------------------------------------------------------------------


def tree_findings(root: Path, rules: Rules) -> list[Finding]:
    read = read_utf8(root)
    found = scan(tracked_names(root), read, rules)
    return sorted(found + missing_ignore_rows(read_required(root, ".gitignore"), rules))


def _report(findings: Sequence[Finding], prefix: str = "") -> int:
    for finding in findings:
        print(f"{prefix}{finding.render()}")
    if any(finding.marker == "owner-tag" for finding in findings):
        print(OLD_FORM_HINT)
    return 1 if findings else 0


def run_tree(root: Path) -> int:
    return _report(tree_findings(root, load_rules(root)))


def run_gitignore(root: Path) -> int:
    rules = load_rules(root)
    missing = missing_ignore_rows(read_required(root, ".gitignore"), rules)
    for f in missing:
        print(f"{f.path}: class A {f.marker}: deny row {f.line} is not a line of .gitignore")
    return 1 if missing else 0


def run_archive(files: Sequence[str], root: Path) -> int:
    rules = load_rules(root)
    codes = [_report(archive_findings(Path(name), rules), f"{Path(name).name}: ") for name in files]
    return max(codes, default=0)


def run_file(paths: Sequence[str], root: Path) -> int:
    rules = load_rules(root)
    names = [repo_relative(root, p) for p in paths]
    return _report(scan(names, read_utf8(root), rules))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hygiene_check")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("tree")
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
            return run_tree(root)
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
