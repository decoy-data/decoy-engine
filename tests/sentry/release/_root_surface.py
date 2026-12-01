"""Loader and reason grammar for the root-surface registry (24zj W0b).

The registry is `tests/sentry/baselines/root-surface.json`: one row per name in
`decoy_engine.__all__`. A reason is one basis token, a space, then evidence text.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import NamedTuple

import decoy_engine

ROOT_SURFACE_PATH = (
    Path(__file__).resolve().parents[3] / "tests" / "sentry" / "baselines" / "root-surface.json"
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
