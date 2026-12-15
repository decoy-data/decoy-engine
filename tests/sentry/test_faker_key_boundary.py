"""KEY-ONE E3 review: the keyed faker has one key boundary, and the strict strategies stay strict."""

from __future__ import annotations

import ast
from pathlib import Path

import pyarrow as pa

from decoy_engine.execution._operator_registry import DETERMINISTIC_FAKER_SOURCE_TYPES

STRATEGIES = (
    Path(__file__).resolve().parents[2] / "src" / "decoy_engine" / "execution" / "_strategies"
)
SOURCE_NAMES = {"source", "nonnull", "values", "series"}


def test_native_faker_admits_no_float_or_timestamp_source() -> None:
    """A float or naive timestamp has no compiled key (the kernel has no binary input), so it must
    stay on the Python route that reads `faker_key_bytes`."""
    for typ in DETERMINISTIC_FAKER_SOURCE_TYPES:
        assert not (pa.types.is_floating(typ) or pa.types.is_timestamp(typ)), typ


def test_no_faker_strategy_hashes_a_source_value_directly() -> None:
    """A faker strategy module must key source values through `faker_key_bytes` (via
    `derive_pool_indices` or `keyed_tokens`), never `hash_array` or `_canonicalize_source`."""
    offenders: list[str] = []
    for path in sorted(STRATEGIES.glob("_faker*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if name not in {"hash_array", "_canonicalize_source", "canonicalize_derive_source"}:
                continue
            used = {n.id for arg in node.args for n in ast.walk(arg) if isinstance(n, ast.Name)}
            if used & SOURCE_NAMES:
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
