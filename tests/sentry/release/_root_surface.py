"""Loader and reason grammar for the root-surface registry (24zj W0b).

The registry is `tests/sentry/baselines/root-surface.json`: one row per name in
`decoy_engine.__all__`. A reason is one basis token, a space, then evidence text.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

import decoy_engine

ROOT_SURFACE_PATH = (
    Path(__file__).resolve().parents[3] / "tests" / "sentry" / "baselines" / "root-surface.json"
)
EXCLUSIONS_PATH = (
    Path(__file__).resolve().parents[3]
    / "tests"
    / "sentry"
    / "baselines"
    / "root-closure-exclusions.json"
)
_NAME = r"[A-Za-z_][A-Za-z0-9_]*"
TARGETS = {
    "cli": r"src/decoy/(?:\w+/)*\w+\.py",
    "platform": r"api/(?:\w+/)*\w+\.py",
    "type-of": rf"{_NAME}|decoy_engine(?:\.{_NAME})+",
    "contract": r"§3\.[1-6]",
    "pairs-with": _NAME,
    "pending": r"W[2-7]",
}
EXCLUSION_CATEGORIES = frozenset(
    {
        "access-capability",
        "column-shape",
        "commit-receipt",
        "compiled-plan",
        "composite-generation",
        "config-model",
        "contract-run-result",
        "contract-scan",
        "declaration-input",
        "detector-mode",
        "detector-pack",
        "detector-result",
        "engine-sink",
        "estimate-band",
        "execution-result",
        "execution-timing",
        "lazy-reader",
        "native-route",
        "pool-cache",
        "post-scan-verdict",
        "profile-model",
        "profile-statistic",
        "progress-event-base",
        "reason-record",
        "route-summary",
        "scan-integrity",
        "strategy-metadata",
        "subset-input",
        "validation-base",
        "vault-commit",
        "vault-secret",
    }
)
# Rows a reviewer need not read: config models and the contract's scan and run-result types.
UNREVIEWED_CATEGORIES = frozenset({"config-model", "contract-scan", "contract-run-result"})
KEPT_KINDS = frozenset({"cli", "platform", "contract", "pairs-with"})
_REASON = re.compile(r"(?P<kind>[a-z-]+):(?P<target>\S+) (?P<evidence>\S.*)")


class Basis(NamedTuple):
    kind: str
    target: str


def parse_basis(reason: str) -> Basis:
    """Return the basis of a reason; raise `ValueError` on an unknown kind or a bad target."""
    match = _REASON.fullmatch(reason)
    if match is None:
        raise ValueError(f"reason {reason!r} is not '<kind>:<target> <evidence>'")
    kind, target = match["kind"], match["target"]
    pattern = TARGETS.get(kind)
    if pattern is None:
        raise ValueError(f"unknown basis kind {kind!r}")
    if re.fullmatch(pattern, target) is None:
        raise ValueError(f"malformed {kind} target {target!r}")
    return Basis(kind, target)


def raw_reasons() -> dict[str, str]:
    doc = json.loads(ROOT_SURFACE_PATH.read_text(encoding="utf-8"))
    return {name: row["reason"] for name, row in doc["entries"].items()}


def root_surface() -> dict[str, Basis]:
    return {name: parse_basis(reason) for name, reason in raw_reasons().items()}


def kept_starts() -> dict[str, object]:
    """Root objects whose basis is a consumer, a contract or a pairing: the closure starts."""
    return {
        name: getattr(decoy_engine, name)
        for name, basis in root_surface().items()
        if basis.kind in KEPT_KINDS
    }


class Exclusion(NamedTuple):
    via: str
    category: str
    text: str


def closure_exclusions() -> dict[str, Exclusion]:
    """Qualified name to its edge source, category and evidence text."""
    doc = json.loads(EXCLUSIONS_PATH.read_text(encoding="utf-8"))
    out: dict[str, Exclusion] = {}
    for name, row in doc["entries"].items():
        reason = row["reason"]
        match = re.fullmatch(r"via:(?P<via>\S+) (?P<text>\S.*)", reason)
        if match is None:
            raise ValueError(f"{name}: reason {reason!r} is not 'via:<source> <text>'")
        out[name] = Exclusion(match["via"], row["category"], match["text"])
    return out


def owner_review_rows() -> list[str]:
    """Qualified names the owner reads in the PR body: every row outside the free categories."""
    rows = closure_exclusions()
    return sorted(n for n, e in rows.items() if e.category not in UNREVIEWED_CATEGORIES)


_OPEN, _CLOSE = "<!-- owner-review-rows -->", "<!-- /owner-review-rows -->"


def check_pr_body(body: str) -> list[str]:
    """Problems between the PR body's marked section and `owner_review_rows()`; empty when equal."""
    lines = body.splitlines()
    if _OPEN not in lines or _CLOSE not in lines:
        return [f"the PR body has no {_OPEN} ... {_CLOSE} section"]
    inside = lines[lines.index(_OPEN) + 1 : lines.index(_CLOSE)]
    listed = [ln.strip().removeprefix("- ").strip("`") for ln in inside if ln.strip()]
    want = owner_review_rows()
    if listed == want:
        return []
    problems = [f"missing from the PR body: {n}" for n in want if n not in listed]
    problems += [f"not an owner-review row: {n}" for n in listed if n not in want]
    # A duplicate or a reorder leaves the sets equal, so each gets its own message.
    problems += [
        f"listed more than once: {n}" for n in sorted({n for n in listed if listed.count(n) > 1})
    ]
    return problems or ["the PR body rows are not in the order of the owner-review list"]


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--check-pr-body":
        problems = check_pr_body(Path(argv[1]).read_text(encoding="utf-8"))
        print("\n".join(problems))
        return 1 if problems else 0
    print("usage: --check-pr-body <file>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
