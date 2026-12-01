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

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

__all__ = ["Registry", "RegistryError", "SkipAudit", "load_registry", "unrun_skips"]

_COLLECTION = "collection skipped"
_SKIPPED = "Skipped: "
_FIELDS = {"cover": ("path", "job"), "skip": ("reason", "runner"), "pending": ("path", "question")}


class RegistryError(ValueError):
    """The registry file is missing, unparsable, or not the schema this module reads."""


@dataclass(frozen=True)
class Registry:
    cover: tuple[str, ...]
    pending: tuple[str, ...]
    reasons: frozenset[str]


@dataclass
class SkipAudit:
    findings: list[str] = field(default_factory=list)
    pending_cases: int = 0
    pending_files: set[str] = field(default_factory=set)


def load_registry(path: Path) -> Registry:
    """Read ci/companion-runs.toml. Any problem raises, so the gate fails instead of auditing nothing."""
    try:
        doc = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"cannot read {path}: {exc}") from exc
    if doc.get("schema") != 1:
        raise RegistryError(f"{path}: schema must be 1")
    rows: dict[str, list[dict[str, object]]] = {}
    for table, keys in _FIELDS.items():
        rows[table] = doc.get(table, [])
        for entry in rows[table]:
            if set(entry) != set(keys) or not all(
                isinstance(entry[k], str) and str(entry[k]).strip() for k in keys
            ):
                raise RegistryError(f"{path}: [[{table}]] entries need non-empty {keys}")
    return Registry(
        cover=tuple(str(e["path"]) for e in rows["cover"]),
        pending=tuple(str(e["path"]) for e in rows["pending"]),
        reasons=frozenset(str(e["reason"]) for e in rows["skip"]),
    )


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


def unrun_skips(roots: list[ET.Element], registry: Registry) -> SkipAudit:
    from _gates_report import _case_id  # lazy: the reporter imports this module

    audit = SkipAudit()
    for case in (c for root in roots for c in root.iter("testcase")):
        skipped = case.find("skipped")
        if skipped is None or skipped.get("type") == "pytest.xfail":
            continue
        case_id = _case_id(case)
        if _under(case_id, registry.cover) is not None:
            continue
        if _under(case_id, registry.pending) is not None:
            audit.pending_cases += 1
            audit.pending_files.add(case_id.split("::", 1)[0])
            continue
        reason = _reason(skipped)
        if reason not in registry.reasons:
            audit.findings.append(f"UNRUN-SKIP {case_id} ({reason})")
    return audit
