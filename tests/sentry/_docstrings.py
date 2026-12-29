"""One AST helper for the sentries that skip docstrings: which string nodes are docstrings.

A sentry that scans string constants must not flag a docstring that names the thing it guards.
The module, each class and each (async) function carry the docstring as the first statement.
"""

from __future__ import annotations

import ast

_SCOPES = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def docstring_constants(tree: ast.AST) -> list[ast.Constant]:
    """Every docstring `ast.Constant` in `tree`: the one walk that finds them."""
    found: list[ast.Constant] = []
    for node in ast.walk(tree):
        if isinstance(node, _SCOPES):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.append(first.value)
    return found


def docstring_ids(tree: ast.AST) -> set[int]:
    """`id()` of every docstring `ast.Constant` in `tree`."""
    return {id(const) for const in docstring_constants(tree)}
