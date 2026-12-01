"""Find skipped tests that no CI lane runs: the runtime half of the companion-runs rule.

A test that skips without the native companion must sit under a path a companion-present CI job
runs, or carry a skip reason that ci/companion-runs.toml lists with the lane that runs it. This
module reads the gate's own JUnit and reports every other skip as `UNRUN-SKIP <id> (<reason>)`.
The registry is an allowlist: an unknown reason fails closed. Stdlib only (tomllib, or tomli on
Python 3.10), so it runs in the gate venv.

`unrun_skips` is the one place that decides whether a skip has a runner. `_gates_report.main`
calls it once; gates.sh turns a finding into exit 1."""

from __future__ import annotations

import ast
import fnmatch
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

__all__ = [
    "HOSTS",
    "KINDS",
    "CoverRow",
    "PendingRow",
    "Registry",
    "RegistryError",
    "SkipAudit",
    "SkipRow",
    "load_registry",
    "parse_registry",
    "unrun_skips",
]

_COLLECTION = "collection skipped"
_SKIPPED = "Skipped: "
_TABLES = {
    "cover": ("path", "job"),
    "skip": ("reason", "runner", "skips_on", "kind"),
    "pending": ("path", "question"),
}
HOSTS = ("linux", "darwin", "win32", "any")
KINDS = ("host", "extra")


class RegistryError(ValueError):
    """The registry file is missing, unparsable, or not the schema this module reads."""


@dataclass(frozen=True)
class CoverRow:
    path: str
    job: str


@dataclass(frozen=True)
class SkipRow:
    reason: str
    runner: str
    skips_on: tuple[str, ...]
    kind: str
    tests: tuple[str, ...] = ()


@dataclass(frozen=True)
class PendingRow:
    path: str
    question: str


@dataclass(frozen=True)
class Registry:
    cover: tuple[CoverRow, ...] = ()
    skips: tuple[SkipRow, ...] = ()
    pending: tuple[PendingRow, ...] = ()


@dataclass
class SkipAudit:
    findings: list[str] = field(default_factory=list)
    pending_cases: int = 0
    pending_files: set[str] = field(default_factory=set)


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _row(table: str, entry: object, where: str) -> CoverRow | SkipRow | PendingRow:
    keys = _TABLES[table]
    optional = {"tests"} if table == "skip" else set()
    if not isinstance(entry, dict) or not set(keys) <= set(entry) <= set(keys) | optional:
        raise RegistryError(
            f"{where}: [[{table}]] entry keys must be {sorted(keys)} (+{sorted(optional)})"
        )
    if table == "skip":
        hosts = entry["skips_on"]
        if not (isinstance(hosts, list) and hosts and all(h in HOSTS for h in hosts)) or len(
            set(hosts)
        ) != len(hosts):
            raise RegistryError(f"{where}: [[skip]] skips_on must be a list of distinct {HOSTS}")
        kind = entry["kind"]
        if kind not in KINDS:
            raise RegistryError(f"{where}: [[skip]] kind must be one of {KINDS}")
        if kind == "extra" and hosts != ["any"]:
            raise RegistryError(f"{where}: [[skip]] an extra row needs skips_on = ['any']")
        if kind == "host" and "any" in hosts:
            raise RegistryError(f"{where}: [[skip]] a host row lists hosts and never 'any'")
        tests = entry.get("tests", [])
        if "tests" in entry and (
            kind != "extra"
            or not tests
            or not isinstance(tests, list)
            or not all(map(_text, tests))
        ):
            raise RegistryError(f"{where}: [[skip]] tests is a non-empty list on an extra row only")
        if not (_text(entry["reason"]) and _text(entry["runner"])):
            raise RegistryError(f"{where}: [[skip]] reason and runner must be non-empty strings")
        return SkipRow(entry["reason"], entry["runner"], tuple(hosts), kind, tuple(tests))
    if not all(_text(entry[k]) for k in keys):
        raise RegistryError(f"{where}: [[{table}]] values must be non-empty strings")
    return (CoverRow if table == "cover" else PendingRow)(*(entry[k] for k in keys))


def parse_registry(doc: dict[str, object], where: str = "registry") -> Registry:
    """The one closed-schema check: unknown keys, duplicate rows, a non-int schema all raise."""
    schema = doc.get("schema")
    if type(schema) is not int or schema != 1:
        raise RegistryError(f"{where}: schema must be the integer 1")
    unknown = sorted(set(doc) - set(_TABLES) - {"schema"})
    if unknown:
        raise RegistryError(f"{where}: unknown top-level keys {unknown}")
    parsed: dict[str, tuple[Any, ...]] = {}
    for table in _TABLES:
        entries = doc.get(table, [])
        if not isinstance(entries, list):
            raise RegistryError(f"{where}: {table} must be an array of tables")
        rows = tuple(_row(table, e, where) for e in entries)
        if len(set(rows)) != len(rows):
            raise RegistryError(f"{where}: duplicate [[{table}]] row")
        parsed[table] = rows
    return Registry(parsed["cover"], parsed["skip"], parsed["pending"])


def load_registry(path: Path) -> Registry:
    """Read ci/companion-runs.toml. Any problem raises, so the gate fails instead of auditing nothing."""
    try:
        doc = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"cannot read {path}: {exc}") from exc
    return parse_registry(doc, str(path))


def _is_glob(path: str) -> bool:
    return "::" not in path and any(ch in path for ch in "*?[")


def _under(case_id: str, paths: tuple[str, ...]) -> str | None:
    """The first row that runs this case: the id itself, a directory or file above it, or a glob."""
    file = case_id.split("::", 1)[0]
    for path in paths:
        if _is_glob(path):
            if fnmatch.fnmatchcase(file, path):
                return path
        elif case_id == path or case_id.startswith((path + "/", path + "::")):
            return path
    return None


def _reason(skipped: ET.Element) -> str:
    """The skip reason. A collection skip keeps it in the third element of its text tuple."""
    message = skipped.get("message", "")
    if message != _COLLECTION:
        return message
    text = (skipped.text or "").strip()
    try:
        parsed = ast.literal_eval(text)
        reason = str(parsed[2])
    except (ValueError, SyntaxError, IndexError, TypeError):
        return text  # unreadable: it matches no listed reason, so it is a finding
    return reason.removeprefix(_SKIPPED)


def _accepts(registry: Registry, reason: str, platform: str) -> bool:
    """A reason row accepts the skip only on a host it lists (or `any`)."""
    host = "linux" if platform.startswith("linux") else platform
    return any(r.reason == reason and ({host, "any"} & set(r.skips_on)) for r in registry.skips)


def unrun_skips(
    roots: list[ET.Element], registry: Registry, platform: str = sys.platform
) -> SkipAudit:
    from _gates_report import _case_id  # lazy: the reporter imports this module

    cover = tuple(c.path for c in registry.cover)
    pending = tuple(p.path for p in registry.pending)
    audit = SkipAudit()
    for case in (c for root in roots for c in root.iter("testcase")):
        skipped = case.find("skipped")
        if skipped is None or skipped.get("type") == "pytest.xfail":
            continue
        case_id = _case_id(case)
        if _under(case_id, cover) is not None:
            continue
        if _under(case_id, pending) is not None:
            audit.pending_cases += 1
            audit.pending_files.add(case_id.split("::", 1)[0])
            continue
        if any(_under(case_id, row.tests) for row in registry.skips if row.tests):
            continue  # an extra row names this test: the CI job runs it, so any reason is fine
        reason = _reason(skipped)
        if not _accepts(registry, reason, platform):
            audit.findings.append(f"UNRUN-SKIP {case_id} ({reason})")
    return audit
