"""Quoted dates in the `when:` predicate: which text a date column takes, and the comparison.

The pandas evaluator cannot make these comparisons for every value: a date column is a column of
`date` objects to it, which equal no text, and it loses a literal past the year 2262. They are made
here on typed values, exact for years 1 to 9999. A blank row follows the rule of the predicate:
only `!=` and `not in` select it.
"""

from __future__ import annotations

import datetime
import operator
import re
from collections.abc import Iterable
from functools import reduce
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import (
    DATE,
    TIMESTAMP,
    TIMESTAMP_TZ,
    compared_family_of_values,
    moments_of,
)
from decoy_engine.expressions._when_parser import (
    BoolOp,
    Compare,
    InList,
    Not,
    WhenExpr,
    leaf_literals,
)

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_FLIPPED = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
_COMPARE = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


def is_iso_date(text: str) -> bool:
    """Whether `text` is a real day written YYYY-MM-DD."""
    if _ISO_DATE.fullmatch(text) is None:
        return False
    try:
        datetime.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def date_leaf(cells: Iterable[Any], leaf: Compare | InList) -> Any:
    """One comparison or membership test on a column of `date` cells, on NumPy days. Any cell that
    is no date is a blank."""
    held = [cell if isinstance(cell, datetime.date) else None for cell in cells]
    days = np.array(held, dtype="datetime64[D]")
    return _tested(days, [np.datetime64(str(text), "D") for text in leaf_literals(leaf)], leaf)


def _tested(cells: Any, wanted: list[Any], leaf: Compare | InList) -> Any:
    if isinstance(leaf, Compare):
        return _COMPARE[_FLIPPED[leaf.op] if leaf.literal_first else leaf.op](cells, wanted[0])
    hit = reduce(operator.or_, [cells == one for one in wanted])
    return ~hit if leaf.negated else hit


def lift_dates(ast: WhenExpr, frame: Any) -> tuple[WhenExpr, Any]:
    """`ast` with each comparison of a date or timestamp column replaced by a test of a new boolean
    column, and `frame` (a pandas one) with those columns."""
    if not frame.columns.is_unique:
        return ast, frame
    families = {name: compared_family_of_values(frame[name]) for name in frame.columns}
    lifted: dict[str, Any] = {}

    def walk(node: WhenExpr) -> WhenExpr:
        if isinstance(node, Not):
            return Not(walk(node.operand))
        if isinstance(node, BoolOp):
            return BoolOp(node.op, tuple(walk(o) for o in node.operands))
        held = families.get(node.ref)
        if held == DATE:
            mask = date_leaf(frame[node.ref], node)
        elif held in (TIMESTAMP, TIMESTAMP_TZ):
            mask = _tested(frame[node.ref], moments_of(leaf_literals(node)), node)
        else:
            return node
        name = f"_d{len(lifted)}"
        lifted[name] = mask
        return Compare(name, "==", True)

    tested = walk(ast)
    return tested, frame.assign(**lifted) if lifted else frame


__all__ = ["date_leaf", "is_iso_date", "lift_dates"]
