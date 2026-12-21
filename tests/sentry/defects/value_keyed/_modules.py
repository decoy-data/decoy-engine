"""The value-replacing draw modules and the one matcher both value-keyed sentries use.

`VALUE_REPLACING_DRAW_MODULES` is the scan scope of `test_one_key_encoder.py` and
`test_value_replacing_draws_are_value_keyed.py`: the modules whose code replaces a source value
with a draw. A module added here is checked by both. `named_calls` is the one call matcher: it
sees a call by its bare name, as a module attribute, or through an import alias.
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / "src" / "decoy_engine"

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
    "generation/pool/_modes/_one_to_one.py",
    "validation/post/_checks/_cardinality.py",
)


def expand(patterns: Collection[str]) -> tuple[str, ...]:
    """The module paths (relative to `decoy_engine`) that match any pattern, sorted."""
    found = {p.relative_to(ROOT).as_posix() for pattern in patterns for p in ROOT.glob(pattern)}
    return tuple(sorted(found))


VALUE_REPLACING_DRAW_MODULES: tuple[str, ...] = expand(SCANNED)


@dataclass(frozen=True)
class NamedCall:
    """A call whose callee is one of the wanted names. `name` is the wanted name it resolves to."""

    name: str
    line: int
    function: str  # the enclosing `Class.method` or function, "" at module level
    node: ast.Call


def _aliases(tree: ast.AST, names: Collection[str]) -> dict[str, str]:
    """`import x as alias` and `from m import name as alias` spellings of a wanted name."""
    out = {name: name for name in names}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                leaf = alias.name.split(".")[-1]
                if alias.asname and leaf in names:
                    out[alias.asname] = leaf
    return out


def _callee(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def named_calls(source: str, names: Collection[str]) -> list[NamedCall]:
    """Every call to one of `names`: bare, as an attribute of anything, or through an alias."""
    tree = ast.parse(source)
    aliases = _aliases(tree, names)
    found: list[NamedCall] = []

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = (*scope, child.name)
            if isinstance(child, ast.Call):
                callee = _callee(child.func)
                if callee in aliases:
                    found.append(NamedCall(aliases[callee], child.lineno, ".".join(scope), child))
            walk(child, inner)

    walk(tree, ())
    return found
