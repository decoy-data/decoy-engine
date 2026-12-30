"""What a `filter` or `derive` expression may hold that Python's parser does not read as pandas does.

Names in backticks, and the functions of the expression language. Pandas evaluates these
expressions and knows none of those functions. `concat(a, b)` is read as `a + b`, so it joins
text exactly as `+` does; the mark on the node lets the type rule refuse what `+` would add. The
other functions belong to the `derived` column of a generate table and are refused by name.
"""

from __future__ import annotations

import ast
import tokenize
import unicodedata
from typing import Any

import numpy as np
import pandas as pd


def unused_prefix(prefix: str, text: str) -> str:
    """`prefix`, made longer until no name in `text` can start with it. Python reads a name in its
    NFKC form, so the text is searched in that form."""
    text = unicodedata.normalize("NFKC", text)
    while prefix in text:
        prefix += "_"
    return prefix


def without_backticks(text: str) -> tuple[str, dict[str, str]]:
    """`text` with a stand-in for each name in backticks, and the names by stand-in. A backtick
    inside a string literal stays."""
    columns: dict[str, str] = {}
    out: list[str] = []
    prefix = unused_prefix("_q", text)
    quote, escaped, at = "", False, 0
    while at < len(text):
        char = text[at]
        end = text.find("`", at + 1) if char == "`" and not quote else -1
        if end > at + 1:
            name = f"{prefix}{len(columns)}"
            columns[name] = text[at + 1 : end]
            out.append(name)
            at = end + 1
            continue
        if quote:
            quote = "" if char == quote and not escaped else quote
            escaped = char == "\\" and not escaped
        elif char in ("'", '"'):
            quote = char
        out.append(char)
        at += 1
    return "".join(out), columns


# Every call of the expression language, and whether a `filter` or `derive` has it. All of them
# stand in a `derived` column (`grammar.lark`; a test holds the two together).
FUNCTIONS = {
    "concat": True,
    "slice": False,
    "days_between": False,
    "if": False,
    "case_when": False,
}
# `if` is a Python keyword, so a call of it is read under this name.
_IF_CALL = "__if__"
GENERATE_ONLY = frozenset(
    _IF_CALL if name == "if" else name
    for name, in_transform in FUNCTIONS.items()
    if not in_transform
)
_JOINS = "joins_text"


def with_if_calls(tokens: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """`tokens` with each `if(...)` call renamed. The `if` of `x if c else y` follows a value."""
    out: list[tuple[int, str]] = []
    for index, token in enumerate(tokens):
        called = token == (tokenize.NAME, "if") and tokens[index + 1][1] == "("
        out.append((tokenize.NAME, _IF_CALL) if called and not _ends_a_value(out) else token)
    return out


def _ends_a_value(before: list[tuple[int, str]]) -> bool:
    if not before:
        return False
    kind, text = before[-1]
    if kind == tokenize.NAME:
        return text not in ("and", "or", "not", "in", "else")
    return kind in (tokenize.NUMBER, tokenize.STRING) or text in (")", "]", "}")


class _JoinsAsSums(ast.NodeTransformer):
    def visit_Call(self, node: ast.Call) -> ast.expr:
        self.generic_visit(node)
        named = isinstance(node.func, ast.Name) and node.func.id == "concat"
        if not named or node.keywords or len(node.args) < 2:
            return node
        joined = node.args[0]
        for part in node.args[1:]:
            joined = ast.copy_location(ast.BinOp(joined, ast.Add(), part), node)
            setattr(joined, _JOINS, True)
        return joined


class _SetsAsLists(ast.NodeTransformer):
    """A set of literals means what a list of them means, and the evaluator knows no set."""

    def visit_Set(self, node: ast.Set) -> ast.expr:
        self.generic_visit(node)
        return ast.copy_location(ast.List(node.elts, ast.Load()), node)


def as_pandas_reads_it(body: ast.expr) -> ast.expr:
    """`body` with each set of literals as a list and each `concat(...)` as a chain of `+`."""
    return _JoinsAsSums().visit(_SetsAsLists().visit(body))


def joins_text(node: ast.expr) -> bool:
    """Whether `node` was written as `concat`."""
    return getattr(node, _JOINS, False)


class NotTextError(Exception):
    """An operand of `concat` evaluated to something that is neither text nor missing."""

    def __init__(self, operand: ast.expr) -> None:
        super().__init__()
        self.operand = operand


def as_text(value: Any, operand: ast.expr) -> Any:
    """An evaluated operand of `concat`, a column or one value, with None for each missing one."""
    cells = pd.Series([value] if np.ndim(value) == 0 else value).astype(object)
    cells = cells.where(cells.notna(), None)
    if pd.api.types.infer_dtype(cells, skipna=True) not in ("string", "empty"):
        raise NotTextError(operand)
    return cells.iloc[0] if np.ndim(value) == 0 else cells
