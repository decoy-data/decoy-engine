"""F31 AE1b1 test G: a mint call is a direct call in a listed function, nowhere else.

``SafeName.identifier``, ``SafePath.local_display`` and ``SafeCount.item_count`` check the calling
frame at run time. This AST walk finds the mistakes before review: under ``src/`` each of those
attributes may appear only as the callee of a call whose enclosing scope is one listed function
(or a method of a listed class). A call inside a comprehension, a lambda, a generator expression
or a nested function is a different code object from the listed one, so it is a finding, and so
is a saved reference. ``getattr(x, "identifier")`` by string is V2-LOG; the run-time gate still
refuses it. The ``MINT_CALLERS`` list stays empty in this slice.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from decoy_engine import _safe_text
from decoy_engine._safe_text import _mint

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
MINTERS = frozenset({"identifier", "local_display", "item_count"})
_SCOPES = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def module_name(path: Path) -> str:
    parts = list(path.relative_to(SRC).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def violations(source: str, module: str, listed: frozenset[str]) -> list[str]:
    """One ``module:line: reason`` per mint attribute that is not a direct call in a listed key."""
    found: list[str] = []

    def walk(node: ast.AST, names: list[str], depth: int, direct: bool) -> None:
        """``names`` is the qualname so far; ``depth`` counts enclosing functions; ``direct`` is
        False once a lambda or comprehension sits between the call and its function."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, [*names, child.name], depth, direct)
            elif isinstance(child, _FUNCTIONS):
                walk(child, [*names, child.name], depth + 1, direct)
            elif isinstance(child, _SCOPES):
                walk(child, names, depth, False)
            else:
                if isinstance(child, ast.Call) and _is_minter(child.func):
                    attr = child.func
                    key = f"{module}:{'.'.join(names)}"
                    if not (depth == 1 and direct and key in listed):
                        found.append(f"{module}:{attr.lineno}: mint call outside a listed function")
                    # the callee is judged; do not judge it again as a bare reference
                    for arg in [*child.args, *(k.value for k in child.keywords)]:
                        walk_one(arg, names, depth, direct)
                    walk_one(attr.value, names, depth, direct)
                    continue
                if _is_minter(child):
                    found.append(f"{module}:{child.lineno}: mint attribute used without a call")
                walk(child, names, depth, direct)

    def walk_one(node: ast.AST, names: list[str], depth: int, direct: bool) -> None:
        holder = ast.Module(body=[], type_ignores=[])
        holder.body = [ast.Expr(value=node)]  # type: ignore[list-item]
        walk(holder, names, depth, direct)

    walk(ast.parse(source), [], 0, True)
    return found


def _is_minter(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr in MINTERS


def test_every_mint_attribute_under_src_is_a_direct_call_in_a_listed_function() -> None:
    listed = _mint.MINT_CALLERS
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        bad += violations(path.read_text(encoding="utf-8"), module_name(path), listed)
    assert bad == []


def test_the_sentry_names_real_mint_builders() -> None:
    """If a builder is renamed the walk would go quiet; this keeps it tied to the leaf."""
    classes = {
        "identifier": _safe_text.SafeName,
        "local_display": _safe_text.SafePath,
        "item_count": _safe_text.SafeCount,
    }
    assert set(classes) == MINTERS
    for attr, cls in classes.items():
        assert callable(getattr(cls, attr))


def test_each_listed_key_names_one_function_in_its_module() -> None:
    for key in _mint.MINT_CALLERS:
        module, _, qualname = key.partition(":")
        path = SRC / Path(*module.split(".")).with_suffix(".py")
        if not path.exists():
            path = SRC / Path(*module.split(".")) / "__init__.py"
        names = [
            n.name
            for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(n, _FUNCTIONS) and n.name == qualname.rsplit(".", 1)[-1]
        ]
        assert len(names) == 1, key


_LISTED = frozenset({"m.mod:shown", "m.mod:Reporter.method"})


@pytest.mark.parametrize(
    "body",
    [
        "def shown(x):\n    return SafeName.identifier(x)",
        "def shown(x):\n    return SafePath.local_display(x)",
        "def shown(x):\n    return SafeCount.item_count(len(x))",
        "class Reporter:\n    def method(self, x):\n        return SafeName.identifier(x)",
    ],
)
def test_a_direct_call_in_a_listed_function_is_green(body: str) -> None:
    assert violations(body, "m.mod", _LISTED) == []


@pytest.mark.parametrize(
    "body",
    [
        "def other(x):\n    return SafeName.identifier(x)",
        "def shown(x):\n    return [SafeName.identifier(i) for i in x]",
        "def shown(x):\n    return {SafeName.identifier(i) for i in x}",
        "def shown(x):\n    return list(SafeName.identifier(i) for i in x)",
        "def shown(x):\n    return (lambda: SafeName.identifier(x))()",
        "def shown(x):\n    def inner():\n        return SafeName.identifier(x)\n    return inner()",
        "def shown(x):\n    f = SafeName.identifier\n    return f(x)",
        "def shown(x):\n    return map(SafePath.local_display, x)",
        "def shown(x):\n    return SafeCount.item_count(SafeName.identifier(x))\n"
        "def other(x):\n    return SafeCount.item_count(1)",
        "SafeName.identifier('x')",
        "class Reporter:\n    SafeName.identifier('x')",
        "class Reporter:\n    def other(self, x):\n        return SafeName.identifier(x)",
    ],
)
def test_a_mint_call_anywhere_else_is_red(body: str) -> None:
    assert violations(body, "m.mod", _LISTED)
