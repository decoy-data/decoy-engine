"""The type rule of `when:` (`_when_types`) read off a parsed `derived` expression.

It judges each comparison, and each `in` list, of one bare column with literals, wherever it sits
in the tree. A comparison of a computed operand, or of two columns, is left to the evaluator.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import lark

from decoy_engine.expressions._lark_parser import CompiledExpression, column_refs
from decoy_engine.expressions._when_parser import Scalar
from decoy_engine.expressions._when_types import WhenTypeMismatch, mismatches

# Rules that only wrap one child, parentheses included.
_WRAPPERS = frozenset(
    [
        "expr",
        "ternary",
        "or_expr",
        "and_expr",
        "not_expr",
        "compare_expr",
        "add_expr",
        "mul_expr",
        "unary_expr",
        "paren_expr",
    ]
)
# What a `null_propagation` mode puts in place of a blank: comparing with it for equality is the
# test for a blank, so it is not a mismatch.
_BLANKS: dict[str, Scalar] = {"sentinel": "", "default": 0}


def _core(node: lark.Tree) -> lark.Tree:
    while node.data in _WRAPPERS and len(node.children) == 1:
        node = node.children[0]
    return node


def _literal(node: lark.Tree) -> Scalar | None:
    """The literal `node` is, as a value of its family; None for anything else."""
    node = _core(node)
    if node.data == "neg_op":
        inner = _literal(node.children[0])
        return inner if isinstance(inner, int | float) else None
    if node.data == "number_lit":
        return float(node.children[0])
    if node.data == "string_lit":
        return str(node.children[0])[1:-1]
    return None


def _column(node: lark.Tree) -> str | None:
    """The column `node` is, when it is a bare reference; the parser's owner reads its name."""
    return next(iter(column_refs(node))) if node.data == "col_ref" else None


def _comparisons(tree: lark.Tree) -> Iterator[tuple[str, str, list[Scalar]]]:
    """Each `(column, operator, literals)` of the expression."""
    for node in tree.iter_subtrees_topdown():
        if node.data != "compare_expr":
            continue
        kids = node.children
        for i in range(1, len(kids), 2):
            left, op, right = _core(kids[i - 1]), str(kids[i]), _core(kids[i + 1])
            if op == "in":
                items = right.children if right.data == "list_literal" else []
                if name := _column(left):
                    yield name, op, [v for v in map(_literal, items) if v is not None]
                continue
            for side, other in ((left, right), (right, left)):
                name, value = _column(side), _literal(other)
                if name and value is not None:
                    yield name, op, [value]


def derived_type_mismatch(
    compiled: CompiledExpression,
    family_of: Callable[[str], str | None],
    null_propagation: str,
) -> WhenTypeMismatch | None:
    """The first comparison of text with a number in the expression, or None. `family_of` is
    asked only for a column that some comparison reads."""
    blank = _BLANKS.get(null_propagation)
    for column, op, literals in _comparisons(compiled.tree):
        if op in ("==", "!=", "in"):
            literals = [v for v in literals if v != blank]
        if not literals:
            continue
        held = family_of(column)
        if held is not None and mismatches(held, literals):
            return WhenTypeMismatch(column, held)
    return None


__all__ = ["derived_type_mismatch"]
