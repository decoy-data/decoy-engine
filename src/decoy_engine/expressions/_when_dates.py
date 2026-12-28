"""Quoted dates in the `when:` predicate: which text a date column takes, and the comparison.

The pandas evaluator cannot make these comparisons for every value: a date column is a column of
`date` objects to it, which equal no text, and it loses a literal past the year 2262. They are made
here on typed values, exact for years 1 to 9999. A blank row follows the rule of the predicate:
only `!=` and `not in` select it.
"""

from __future__ import annotations

import datetime
import re
from collections.abc import Iterable
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import (
    DATE,
    TIMESTAMP,
    TIMESTAMP_TZ,
    compared_family_of_values,
    decoded,
    moment_of,
)
from decoy_engine.expressions._exact_numbers import (
    decimal_leaf,
    holds_exact_numbers,
    int_leaf,
    is_narrow_float,
    is_number,
    is_wide,
    narrow_float_leaf,
    tested,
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
    return tested(days, [np.datetime64(str(text), "D") for text in leaf_literals(leaf)], leaf)


def moment_leaf(cells: Any, leaf: Compare | InList) -> Any:
    """One comparison or membership test on a timestamp column. Each literal names a fixed moment
    (`contracts.value_kind.moment_of`)."""
    return tested(cells, [moment_of(str(text)) for text in leaf_literals(leaf)], leaf)


def column_leaf(cells: Any, held: str | None, leaf: Compare | InList) -> Any:
    """One comparison or membership test on a date, a timestamp, an integer, a decimal or a narrow
    float column, or None for any other column. A `when:` and a transform both take the answer from here."""
    if held == DATE:
        return date_leaf(cells, leaf)
    if held in (TIMESTAMP, TIMESTAMP_TZ):
        return moment_leaf(cells, leaf)
    if holds_exact_numbers(cells, held):
        return decimal_leaf(cells, leaf)
    if cells.dtype.kind in "iu" and all(is_number(value) for value in leaf_literals(leaf)):
        return int_leaf(cells, leaf, is_wide(cells))
    if is_narrow_float(cells):
        return narrow_float_leaf(cells, leaf)
    return None


def lift_dates(ast: WhenExpr, frame: Any) -> tuple[WhenExpr, Any]:
    """`ast` with each comparison replaced by a test of a new boolean column where the evaluator
    cannot be trusted: on a date, on a timestamp, and on every column whose dtype is not a NumPy one,
    because its missing marker gives a missing answer. `frame` (a pandas one) gets those columns."""
    if not frame.columns.is_unique:
        return ast, frame
    plain = {name: decoded(frame[name]) for name in frame.columns}
    changed = {name: values for name, values in plain.items() if values is not frame[name]}
    frame = frame.assign(**changed) if changed else frame
    families = {name: compared_family_of_values(values) for name, values in plain.items()}
    lifted: dict[str, Any] = {}

    def walk(node: WhenExpr) -> WhenExpr:
        if isinstance(node, Not):
            return Not(walk(node.operand))
        if isinstance(node, BoolOp):
            return BoolOp(node.op, tuple(walk(o) for o in node.operands))
        cells = plain.get(node.ref)
        if cells is None or cells.dtype.kind in "iu":  # `_when_gate` compares integers exactly
            return node
        mask = column_leaf(cells, families[node.ref], node)
        if mask is None and isinstance(cells.dtype, np.dtype):
            return node
        if mask is None:  # a dtype with a missing marker of its own
            mask = tested(cells, list(leaf_literals(node)), node)
        name = f"_d{len(lifted)}"
        lifted[name] = mask
        return Compare(name, "==", True)

    walked = walk(ast)
    return walked, frame.assign(**lifted) if lifted else frame


__all__ = [
    "column_leaf",
    "date_leaf",
    "is_iso_date",
    "lift_dates",
]
