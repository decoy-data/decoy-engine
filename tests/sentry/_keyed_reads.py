"""The keyed reads of a syntax tree, for the sentries that say who reads an option."""

from __future__ import annotations

import ast
from collections.abc import Iterator


def keyed_reads(tree: ast.AST) -> Iterator[tuple[ast.expr, ast.expr]]:
    """`(receiver, key)` of every `get`, `pop` or `setdefault` call and every subscript."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
            if node.func.attr in {"get", "pop", "setdefault"}:
                yield node.func.value, node.args[0]
        elif isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            yield node.value, node.slice
