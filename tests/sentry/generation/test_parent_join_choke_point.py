"""GSA S3b: the parent join and its two refusals have one owner.

`relational/_parent_lookup.py` builds and probes the parent index and is the only module that
raises `runtime.parent_lookup_key_missing` and `runtime.parent_lookup_key_not_unique`. The
streamed `inherit` column and the legacy copy both call it, so a second join written beside it
cannot refuse differently. The registry that defines the codes is the one other place that
names them.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
OWNER = "generation/relational/_parent_lookup.py"
CODES = {"PARENT_LOOKUP_KEY_MISSING", "PARENT_LOOKUP_KEY_NOT_UNIQUE"}
DEFINITIONS = ("reasons/",)


def scan(source: str, rel: str) -> list[str]:
    """Every mention of either code outside the owner and the registry."""
    if rel == OWNER or rel.startswith(DEFINITIONS):
        return []
    tree = ast.parse(source)
    bad: list[str] = []
    for node in ast.walk(tree):
        name = None
        if isinstance(node, ast.Attribute):
            name = node.attr
        elif isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.alias):
            name = node.name
        if name in CODES:
            bad.append(f"{rel}:{getattr(node, 'lineno', 0)} names {name}")
    return bad


def test_only_the_parent_lookup_module_raises_the_join_refusals() -> None:
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        bad += scan(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    assert bad == []


def test_the_owner_really_names_both_codes_so_the_walk_cannot_go_empty() -> None:
    text = (SRC / OWNER).read_text(encoding="utf-8")
    assert all(code in text for code in CODES)


@pytest.mark.parametrize(
    "snippet",
    [
        "raise GenerationError(code=reasons.runtime.PARENT_LOOKUP_KEY_MISSING, message='x')",
        "from decoy_engine.reasons.runtime import PARENT_LOOKUP_KEY_NOT_UNIQUE as c",
        "code = PARENT_LOOKUP_KEY_MISSING",
    ],
)
def test_a_seeded_second_join_is_seen(snippet: str) -> None:
    assert scan(snippet, "generation/relational/_inherit_stream.py")
