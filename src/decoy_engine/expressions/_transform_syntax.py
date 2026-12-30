"""What a `filter` or `derive` expression may hold that Python's parser does not read as pandas does.

Names in backticks, sets of literals, and calls of the expression language: pandas evaluates
these expressions and knows none of those functions, so each call is refused by name.
"""

from __future__ import annotations

import ast
import tokenize
import unicodedata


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


# Every call of the expression language. Each stands in a `derived` column (`grammar.lark`; a test
# holds the two together) and none in a `filter` or `derive`, which pandas evaluates.
FUNCTIONS = frozenset({"case_when", "concat", "days_between", "if", "slice"})
# `if` is a Python keyword, so a call of it is read under this name.
_IF_CALL = "__if__"
GENERATE_ONLY = FUNCTIONS - {"if"} | {_IF_CALL}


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


class SetsAsLists(ast.NodeTransformer):
    """A set of literals means what a list of them means, and the evaluator knows no set."""

    def visit_Set(self, node: ast.Set) -> ast.expr:
        self.generic_visit(node)
        return ast.copy_location(ast.List(node.elts, ast.Load()), node)
