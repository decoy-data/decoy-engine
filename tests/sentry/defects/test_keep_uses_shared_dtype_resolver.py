"""GEO-KEEP K3 reads a declared `dtype` through the one shared resolver.

`plan/checks/_composite_keep.py` imports `declared_arrow_type` and the exact text predicate. It
defines no spelling table of its own: a local alias set would drift from the resolver the chunked
FK check uses, and an unknown spelling such as `large_utf8` could then pass one check and fail
the other. The handler's runtime check reads the actual Arrow type with `is_text` and has no
spelling table either.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
K3_MODULES = ("plan/checks/_composite_keep.py", "execution/_strategies/_composite.py")
DTYPE_WORDS = frozenset({"string", "large_string", "utf8", "large_utf8", "str", "object"})


def _tree(rel: str) -> ast.Module:
    return ast.parse((SRC / rel).read_text(encoding="utf-8"))


def local_spelling_tables(tree: ast.Module) -> list[int]:
    """Lines of any dict, set, list or tuple literal that holds two or more dtype spellings."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Dict, ast.Set, ast.List, ast.Tuple)):
            keys = node.keys if isinstance(node, ast.Dict) else node.elts
            words = {
                k.value for k in keys if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            if len(words & DTYPE_WORDS) >= 2:
                found.append(node.lineno)
    return found


def test_the_scan_sees_a_seeded_local_alias_set() -> None:
    seeded = ast.parse('TEXT = {"string", "large_string", "large_utf8"}\n')
    assert local_spelling_tables(seeded) == [1]
    assert local_spelling_tables(ast.parse('NAME = "string"\n')) == []


@pytest.mark.parametrize("rel", K3_MODULES)
def test_no_k3_module_keeps_its_own_spelling_table(rel: str) -> None:
    assert local_spelling_tables(_tree(rel)) == []


def test_the_plan_check_imports_the_shared_resolver_and_text_predicate() -> None:
    imported = {
        (node.module, alias.name)
        for node in ast.walk(_tree("plan/checks/_composite_keep.py"))
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert ("decoy_engine.contracts.declared_dtype", "declared_arrow_type") in imported
    assert ("decoy_engine._arrow_types", "is_text") in imported


def test_the_plan_check_calls_the_resolver() -> None:
    calls = {
        n.func.id
        for n in ast.walk(_tree("plan/checks/_composite_keep.py"))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert {"declared_arrow_type", "is_text"} <= calls
