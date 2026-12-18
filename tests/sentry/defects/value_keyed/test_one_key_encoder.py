"""MASK-VALUE-KEYED S2 sentry: every value-keyed draw takes its key bytes from `faker_key_bytes`.

The strict encoders (`_canonicalize_source`, `canonicalize_derive_source`, `hash_array`) refuse
floats and naive timestamps, so a value-replacing draw that still calls one would turn those
sources into a refusal. The scan walks the syntax tree of the draw modules and fails on a call to
one of them, by its name, an attribute spelling, or an import alias. `PENDING` lists the modules a
later slice converts, each with its slice; that slice deletes its own entry and S6 asserts the map
is empty.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / "src" / "decoy_engine"
STRICT = frozenset({"_canonicalize_source", "canonicalize_derive_source", "hash_array"})

SCANNED = (
    "execution/_strategies/_faker*.py",
    "execution/_strategies/_categorical.py",
    "execution/_strategies/_composite.py",
    "execution/_strategies/_code_set.py",
    "execution/_strategies/_formula.py",
    "transforms/code_set.py",
    "transforms/formula.py",
    "generation/composite/*.py",
    "execution/out_of_core/_mask_group_b.py",
    "generation/pool/_modes/_value_keyed_modes.py",
    "validation/post/_checks/_cardinality.py",
)

# Module -> the slice that converts it. Each slice deletes only its own entries.
PENDING: dict[str, str] = {
    f"generation/composite/{name}.py": "S3"
    for name in ("_address", "_custom", "_name_email", "_person", "_provider")
}

# A position-keyed lane the value-keyed rules can no longer reach (plan section 15 keeps the code).
UNREACHABLE_POSITION_LANE: dict[str, str] = {
    "execution/_strategies/_faker_positional.py": "positional uuid draw, unreachable since S2",
}


def strict_calls(source: str) -> list[int]:
    """Line numbers of calls to a strict encoder, through its name, an attribute or an alias."""
    tree = ast.parse(source)
    aliases = set(STRICT)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name.split(".")[-1] in STRICT and alias.asname:
                    aliases.add(alias.asname)
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name in aliases:
            lines.append(node.lineno)
    return lines


def _modules() -> list[str]:
    found = {p.relative_to(ROOT).as_posix() for pattern in SCANNED for p in ROOT.glob(pattern)}
    return sorted(found)


def test_the_scan_sees_a_seeded_bypass_in_every_spelling():
    assert strict_calls("_canonicalize_source(v)") == [1]
    assert strict_calls("m.hash_array(k)") == [1]
    assert strict_calls("from x import canonicalize_derive_source as c\nc(v)") == [2]
    assert strict_calls("faker_key_bytes(v)") == []


def test_no_draw_module_calls_a_strict_encoder():
    bad = {
        rel: lines
        for rel in _modules()
        if rel not in PENDING
        and rel not in UNREACHABLE_POSITION_LANE
        and (lines := strict_calls((ROOT / rel).read_text(encoding="utf-8")))
    }
    assert not bad, f"key the draw with faker_key_bytes: {bad}"


def test_every_exemption_still_needs_its_entry():
    for rel in (*PENDING, *UNREACHABLE_POSITION_LANE):
        assert (ROOT / rel).exists(), f"stale entry {rel}"
        assert strict_calls((ROOT / rel).read_text(encoding="utf-8")), f"drop the entry for {rel}"
