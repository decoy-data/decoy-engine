"""The value-replacing draw modules and the one matcher both value-keyed sentries use.

`VALUE_REPLACING_DRAW_MODULES` is the scan scope of `test_one_key_encoder.py` and
`test_value_replacing_draws_are_value_keyed.py`: the modules whose code replaces a source value
with a draw. A module added here is checked by both. `named_calls` finds calls through the one
sentry resolver (`tests/sentry/_call_resolution.py`) and adds each call's qualified function.
"""

from __future__ import annotations

import ast
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from tests.sentry._call_resolution import resolved_calls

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


def _qualified_scopes(tree: ast.AST) -> dict[int, str]:
    """`id(call)` -> the enclosing `Class.method` or function of each call, "" at module level."""
    scope_of: dict[int, str] = {}

    def walk(node: ast.AST, scope: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = (*scope, child.name)
            if isinstance(child, ast.Call):
                scope_of[id(child)] = ".".join(scope)
            walk(child, inner)

    walk(tree, ())
    return scope_of


def named_calls(source: str, names: Collection[str]) -> list[NamedCall]:
    """Every call to one of `names`, as the one sentry resolver sees it (`_call_resolution`): the
    bare name, an import alias, a plain re-binding (`pick = module.target`) or an attribute."""
    tree = ast.parse(source)
    scope_of = _qualified_scopes(tree)
    found = [
        NamedCall(name, call.lineno, scope_of[id(call)], call)
        for name in names
        for call in resolved_calls(tree, name)
    ]
    return sorted(found, key=lambda c: (c.line, c.node.col_offset))
