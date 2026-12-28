"""Quoted dates in the `when:` predicate: which text a date column takes, and the comparison.

The pandas evaluator cannot make these comparisons for every value: a date column is a column of
`date` objects to it, which equal no text, and it loses a literal past the year 2262. They are made
here on typed values, exact for years 1 to 9999. A blank row follows the rule of the predicate:
only `!=` and `not in` select it.
"""

from __future__ import annotations

import datetime
import decimal
import operator
import re
from collections.abc import Iterable
from functools import reduce
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import (
    DATE,
    DECIMAL,
    INTEGER,
    NUMBER,
    TIMESTAMP,
    TIMESTAMP_TZ,
    WrittenFloat,
    compared_family_of_values,
    decoded,
    kind_of_values,
    moment_of,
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
# The one table of the six comparisons: what each becomes with its sides swapped, and what it does.
FLIPPED = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
COMPARE = {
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


def moment_leaf(cells: Any, leaf: Compare | InList) -> Any:
    """One comparison or membership test on a timestamp column. Each literal names a fixed moment
    (`contracts.value_kind.moment_of`)."""
    return _tested(cells, [moment_of(str(text)) for text in leaf_literals(leaf)], leaf)


def column_leaf(cells: Any, held: str | None, leaf: Compare | InList) -> Any:
    """One comparison or membership test on a date, a timestamp, a decimal or a narrow float column,
    or None for any other column. A `when:` and a transform both take the answer from here."""
    if held == DATE:
        return date_leaf(cells, leaf)
    if held in (TIMESTAMP, TIMESTAMP_TZ):
        return moment_leaf(cells, leaf)
    boxed = held == NUMBER and getattr(cells.dtype, "kind", "O") == "O"
    if boxed and kind_of_values(cells) <= {DECIMAL, INTEGER}:
        return _decimal_leaf(cells, leaf)
    if is_narrow_float(cells):
        return narrow_float_leaf(cells, leaf)
    return None


def _decimal_leaf(cells: Any, leaf: Compare | InList) -> Any:
    """`leaf` on exact numbers: a literal is the decimal that is written, never its float."""
    present = cells.notna().to_numpy(dtype=bool)
    values = cells.to_numpy(dtype=object)[present]
    wanted = [_as_written(value) for value in leaf_literals(leaf)]
    op, negated = _direction(leaf)
    hit = np.zeros(len(cells), dtype=bool)
    hit[present] = reduce(
        operator.or_, [np.asarray(COMPARE[op](values, one), dtype=bool) for one in wanted]
    )
    return ~hit if negated else hit


def _as_written(value: Any) -> Any:
    if isinstance(value, WrittenFloat):
        return value.written
    return decimal.Decimal(repr(float(value))) if isinstance(value, float) else value


def _direction(leaf: Compare | InList) -> tuple[str, bool]:
    """The comparison to make, and whether its answer is negated."""
    if isinstance(leaf, InList):
        return "==", leaf.negated
    op = FLIPPED[leaf.op] if leaf.literal_first else leaf.op
    return ("==", True) if op == "!=" else (op, False)


def is_narrow_float(cells: Any) -> bool:
    """Whether a column holds floats of less than 64 bits."""
    dtype = getattr(cells, "dtype", None)
    return getattr(dtype, "kind", "") == "f" and getattr(dtype, "itemsize", 8) < 8


def narrow_float_leaf(cells: Any, leaf: Compare | InList) -> Any:
    """`leaf` at the precision of the column, so `rate in [0.1]` finds what `rate == 0.1` finds."""
    kind = np.dtype(f"f{cells.dtype.itemsize}").type
    with np.errstate(over="ignore"):
        wanted = [kind(value) for value in leaf_literals(leaf)]
    return _tested(cells, wanted, leaf)


def _tested(cells: Any, wanted: list[Any], leaf: Compare | InList) -> Any:
    """`leaf` as a plain bool array. A blank is no match for the comparison itself, in every storage
    form, and only then is a `!=` or `not in` negated, so a blank row is selected by those."""
    op, negated = _direction(leaf)
    hit = reduce(operator.or_, [_plain(COMPARE[op](cells, one)) for one in wanted])
    return ~hit if negated else hit


def _plain(result: Any) -> Any:
    """A comparison result as a NumPy bool array: a missing answer of a nullable column is False."""
    if isinstance(result, np.ndarray):
        return result
    return result.to_numpy(dtype=bool, na_value=False)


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
            mask = _tested(cells, list(leaf_literals(node)), node)
        name = f"_d{len(lifted)}"
        lifted[name] = mask
        return Compare(name, "==", True)

    tested = walk(ast)
    return tested, frame.assign(**lifted) if lifted else frame


__all__ = [
    "COMPARE",
    "FLIPPED",
    "column_leaf",
    "date_leaf",
    "is_iso_date",
    "is_narrow_float",
    "lift_dates",
    "narrow_float_leaf",
]
