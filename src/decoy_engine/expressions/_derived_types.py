"""The literal type rule (`_when_types.literal_problem`) read off a parsed `derived` expression.

It judges each comparison, and each `in` list, of one bare column with literals, wherever it sits
in the tree. A comparison of a computed operand, or of two columns, is left to the evaluator.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import lark

from decoy_engine.contracts.value_kind import DATE, TIMESTAMP, TIMESTAMP_TZ
from decoy_engine.expressions._lark_parser import CompiledExpression, column_refs
from decoy_engine.expressions._when_parser import Scalar
from decoy_engine.expressions._when_types import (
    WhenTypeMismatch,
    WhenTypeProblem,
    literal_problem,
)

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


def _literal(node: lark.Tree) -> tuple[Scalar | None] | None:
    """`(value,)` when `node` is a literal, with None for `None`; None for anything else."""
    node = _core(node)
    if node.data == "neg_op":
        inner = _literal(node.children[0])
        return inner if inner and isinstance(inner[0], int | float) else None
    if node.data == "number_lit":
        return (float(node.children[0]),)
    if node.data == "string_lit":
        return (str(node.children[0])[1:-1],)
    if node.data in ("true_lit", "false_lit"):
        return (node.data == "true_lit",)
    return (None,) if node.data == "none_lit" else None


def _column(node: lark.Tree) -> str | None:
    """The column `node` is, when it is a bare reference; the parser's owner reads its name."""
    return next(iter(column_refs(node))) if node.data == "col_ref" else None


def _comparisons(tree: lark.Tree) -> Iterator[tuple[str, str, list[Scalar | None]]]:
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
                    yield name, op, [found[0] for found in map(_literal, items) if found]
                continue
            for side, other in ((left, right), (right, left)):
                name, found = _column(side), _literal(other)
                if name and found:
                    yield name, op, [found[0]]


def _problem(held: str | None, value: Scalar | None) -> WhenTypeProblem | None:
    """`literal_problem` as this evaluator needs it: it compares plain Python values, so `None`
    matches nothing and a date or timestamp never matches a literal."""
    if value is None:
        return WhenTypeProblem.NO_VALUE
    if held in (DATE, TIMESTAMP, TIMESTAMP_TZ):
        return WhenTypeProblem.DATE_NOT_COMPARED
    return literal_problem(held, value)


def derived_type_mismatch(
    compiled: CompiledExpression,
    family_of: Callable[[str], str | None],
    null_propagation: str,
) -> WhenTypeMismatch | None:
    """The first comparison of two types in the expression, or None. `family_of` gives what a
    column holds (`contracts.value_kind.compared_family_of_type`), and is asked only for a column
    that some comparison reads."""
    blank = _BLANKS.get(null_propagation)
    for column, op, literals in _comparisons(compiled.tree):
        if blank is not None and op in ("==", "!=", "in"):
            literals = [v for v in literals if v != blank or isinstance(v, bool)]
        if not literals:
            continue
        held = family_of(column)
        for value in literals:
            problem = _problem(held, value)
            if problem is not None:
                return WhenTypeMismatch(column, problem)
    return None


__all__ = ["derived_type_mismatch"]
