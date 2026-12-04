"""LARGE-STRING-CAST S3a (AT-10): the unified slice changes a source table's text width in one place.

`narrow_targeted_text` in `execution/pipeline/_text_boundary.py` is the only caller of
`narrow_text` among the three files the row touches, and none of them casts to a text type.
Covered spellings: `x.cast(pa.string())`, `x.cast(pa.large_string())`, `x.cast("string")`,
`pc.cast(x, ...)`, and `narrow_text` reached by name, alias, or module alias.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "execution"
CALLERS = (SRC / "_unified_slice_admission.py", SRC / "_unified_slice.py")
BOUNDARY = SRC / "pipeline" / "_text_boundary.py"

_TEXT_TYPES = {"string", "large_string", "utf8", "large_utf8"}


def _is_text_type(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        func = node.func
        return isinstance(func, ast.Attribute) and func.attr in _TEXT_TYPES
    return isinstance(node, ast.Constant) and node.value in _TEXT_TYPES


def scan(source: str) -> tuple[list[int], list[int]]:
    """Line numbers of calls to `narrow_text` and of casts to a text type."""
    tree = ast.parse(source)
    aliases = {"narrow_text"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            aliases |= {a.asname for a in node.names if a.name == "narrow_text" and a.asname}
    narrows: list[int] = []
    casts: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (isinstance(func, ast.Name) and func.id in aliases) or (
            isinstance(func, ast.Attribute) and func.attr == "narrow_text"
        ):
            narrows.append(node.lineno)
        if isinstance(func, ast.Attribute) and func.attr == "cast":
            if any(_is_text_type(a) for a in [*node.args, *(k.value for k in node.keywords)]):
                casts.append(node.lineno)
    return narrows, casts


_SEEDED_CASTS = [
    "x.cast(pa.string())",
    "x.cast(pa.large_string())",
    "x.cast('string')",
    "pc.cast(x, pa.string())",
    "x.cast(target_type=pa.large_string())",
]
_SEEDED_NARROWS = [
    "narrow_text(x)",
    "from a import narrow_text as n\nn(x)",
    "import a\na.narrow_text(x)",
]


@pytest.mark.parametrize("source", _SEEDED_CASTS)
def test_the_scanner_flags_each_cast_spelling(source: str) -> None:
    assert scan(source)[1]


@pytest.mark.parametrize("source", _SEEDED_NARROWS)
def test_the_scanner_flags_each_narrow_spelling(source: str) -> None:
    assert scan(source)[0]


def test_the_scanner_ignores_a_non_text_cast() -> None:
    assert scan("x.cast(pa.int64())") == ([], [])


@pytest.mark.parametrize("path", CALLERS, ids=lambda p: p.name)
def test_the_unified_slice_files_neither_narrow_nor_cast_text(path: Path) -> None:
    narrows, casts = scan(path.read_text())
    assert narrows == []
    assert casts == []


def test_the_boundary_module_narrows_and_never_casts() -> None:
    narrows, casts = scan(BOUNDARY.read_text())
    assert narrows
    assert casts == []
