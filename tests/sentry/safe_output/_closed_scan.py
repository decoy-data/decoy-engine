"""The rules of the closed-source sentries (F31 AE1b2).

``SafeText.from_closed_source`` may be called only from the functions in
``_safe_text._closed.CLOSED_SOURCES``. This walk checks the call sites under ``src/`` and gives
each listed function a key with a hash of its text, so an edit to a closed source is a new key
that the ratchet turns into a review. The hash form (Codex V1-4): the function name, then
``ast.unparse`` of its arguments, of each decorator, of its return annotation and of each body
statement except a leading docstring, joined by newlines, SHA-256, first 16 hex characters.
``ast.dump`` of the ``FunctionDef`` is not used: Python 3.12 adds a ``type_params`` field to it.
The closed sources hold no f-string, whose unparse differs by version.
"""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterable
from pathlib import Path

ATTR = "from_closed_source"
_SCOPES = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def call_findings(source: str, module: str, listed: Iterable[str]) -> list[str]:
    """One ``module:line: reason`` per use of the builder that is not a direct call in a closed
    source. A call inside a nested function, a lambda or a comprehension runs another code
    object than the listed one, and a saved reference could be called from anywhere."""
    allowed = frozenset(listed)
    tree = ast.parse(source)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    found: list[str] = []

    def walk(node: ast.AST, scopes: list[tuple[str, str]], direct: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, [*scopes, ("class", child.name)], direct)
            elif isinstance(child, _FUNCTIONS):
                walk(child, [*scopes, ("def", child.name)], direct)
            elif isinstance(child, _SCOPES):
                walk(child, scopes, False)
            else:
                if isinstance(child, ast.Attribute) and child.attr == ATTR:
                    if id(child) not in called:
                        found.append(f"{module}:{child.lineno}: builder used without a call")
                    elif not _is_closed(scopes, direct, module, allowed):
                        found.append(f"{module}:{child.lineno}: call outside a closed source")
                walk(child, scopes, direct)

    walk(tree, [], True)
    return found


def _is_closed(
    scopes: list[tuple[str, str]], direct: bool, module: str, allowed: frozenset[str]
) -> bool:
    return (
        direct
        and len(scopes) == 1
        and scopes[0][0] == "def"
        and f"{module}:{scopes[0][1]}" in allowed
    )


def module_functions(tree: ast.Module, name: str) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Every function with ``name`` anywhere in the module (a key must find exactly one)."""
    return [n for n in ast.walk(tree) if isinstance(n, _FUNCTIONS) and n.name == name]


def function_hash(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and _is_docstring(body[0].value):
        body = body[1:]
    parts = [
        fn.name,
        ast.unparse(fn.args),
        *(ast.unparse(d) for d in fn.decorator_list),
        ast.unparse(fn.returns) if fn.returns is not None else "",
        *(ast.unparse(s) for s in body),
    ]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def _is_docstring(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def key_for(source: str, key: str) -> str | None:
    """``module:name::hash`` for ``key``, or ``None`` when the module holds no single
    module-level function of that name."""
    module, _, name = key.partition(":")
    tree = ast.parse(source)
    found = module_functions(tree, name)
    top = [n for n in tree.body if n in found]
    if len(found) != 1 or len(top) != 1:
        return None
    return f"{module}:{name}::{function_hash(found[0])}"


def module_path(src: Path, module: str) -> Path:
    path = src / Path(*module.split("."))
    return path.with_suffix(".py") if path.with_suffix(".py").exists() else path / "__init__.py"


def live_keys(src: Path, listed: Iterable[str]) -> set[str]:
    """The baseline key of every listed function (a key with no function is left out)."""
    keys: set[str] = set()
    for key in sorted(listed):
        path = module_path(src, key.partition(":")[0])
        made = key_for(path.read_text(encoding="utf-8"), key) if path.exists() else None
        if made is not None:
            keys.add(made)
    return keys


def module_name(src: Path, path: Path) -> str:
    parts = list(path.relative_to(src).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def tree_findings(src: Path, listed: Iterable[str]) -> list[str]:
    found: list[str] = []
    for path in sorted(src.rglob("*.py")):
        found += call_findings(path.read_text(encoding="utf-8"), module_name(src, path), listed)
    return found


def string_constants(root: Path) -> frozenset[str]:
    """Every string constant in a file under ``root``. An f-string is not a constant."""
    out: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                out.add(node.value)
    return frozenset(out)


def summary_findings(summaries: dict[str, object], constants: frozenset[str]) -> list[str]:
    """``<namespace>.<code>`` of each entry whose summary cannot be sealed as safe text."""
    return [
        ident
        for ident, summary in sorted(summaries.items())
        if type(summary) is not str
        or not 1 <= len(summary) <= 512  # the closed-text limit in _safe_text
        or not summary.isprintable()
        or summary not in constants
    ]
