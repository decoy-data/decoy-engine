"""The comparisons of a column with literals that the pandas evaluator does not make exactly.

Pandas compares an integer with a float literal through float64, a decimal with the float of a
literal, and a list with a narrow float column at 64 bits. A `when:` and a transform both take these
answers from here. A blank follows the rule of the predicate: only `!=` and `not in` select it.
"""

from __future__ import annotations

import ast
import decimal
import math
import operator
from functools import reduce
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import (
    DECIMAL,
    INTEGER,
    NUMBER,
    WrittenFloat,
    kind_of_values,
)
from decoy_engine.expressions._when_parser import Compare, InList, leaf_literals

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
# The integers a float64 holds exactly. A value or integer literal outside it is compared as a
# Python int, so no route rounds it.
EXACT_FLOAT_INT = 2**53
# A decimal is made and compared in this context, never in that of the caller.
_CONTEXT = decimal.Context(traps=[decimal.InvalidOperation])


LISTS = (ast.List, ast.Tuple)


def as_leaf(
    ref: str, values: tuple[Any, ...], op: ast.cmpop, other: ast.expr, *, literal_first: bool
) -> Compare | InList | None:
    if isinstance(op, (ast.In, ast.NotIn)):
        return None if literal_first else InList(ref, values, negated=isinstance(op, ast.NotIn))
    if isinstance(other, LISTS):
        return None
    return Compare(ref, _SIGNS[type(op)], values[0], literal_first=literal_first)


_SIGNS: dict[type[ast.cmpop], str] = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}


def direction(leaf: Compare | InList) -> tuple[str, bool]:
    """The comparison to make, and whether its answer is negated."""
    if isinstance(leaf, InList):
        return "==", leaf.negated
    op = FLIPPED[leaf.op] if leaf.literal_first else leaf.op
    return ("==", True) if op == "!=" else (op, False)


def tested(cells: Any, wanted: list[Any], leaf: Compare | InList) -> Any:
    """`leaf` as a plain bool array. A blank is no match for the comparison itself, in every storage
    form, and only then is a `!=` or `not in` negated, so a blank row is selected by those."""
    op, negated = direction(leaf)
    hit = reduce(operator.or_, [_plain(COMPARE[op](cells, one)) for one in wanted])
    return ~hit if negated else hit


def _plain(result: Any) -> Any:
    """A comparison result as a NumPy bool array: a missing answer of a nullable column is False."""
    if isinstance(result, np.ndarray):
        return result.astype(bool)
    return result.to_numpy(dtype=bool, na_value=False)


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_written(value: Any) -> Any:
    """A float literal as the decimal that is written, any other value as it is."""
    if not isinstance(value, float):
        return value
    text = value.text if isinstance(value, WrittenFloat) else repr(float(value))
    return decimal.Decimal(text, _CONTEXT)


def python_number_leaf(cells: Any, held: str | None, leaf: Compare | InList) -> Any:
    """`leaf` on a number column that holds Python numbers, or None for any other column. Beside a
    decimal a literal is the decimal that is written; beside integers only it counts as in
    `int_leaf`."""
    if held != NUMBER or getattr(cells.dtype, "kind", "O") != "O":
        return None
    kinds = kind_of_values(cells)
    if not kinds <= {DECIMAL, INTEGER}:
        return None
    if DECIMAL not in kinds:
        return _boxed_leaf(cells, list(leaf_literals(leaf)), leaf)
    with decimal.localcontext(_CONTEXT):
        return _boxed_leaf(cells, [_as_written(value) for value in leaf_literals(leaf)], leaf)


def python_numbers(cells: np.ndarray) -> np.ndarray:
    """`cells` as Python numbers, which calculate and compare exactly. A NumPy integer does not, also
    not in an object column."""
    if cells.dtype.kind in "iu":
        return cells.astype(object)
    return np.array([int(v) if isinstance(v, np.integer) else v for v in cells], dtype=object)


def _boxed_leaf(cells: Any, wanted: list[Any], leaf: Compare | InList) -> Any:
    """`leaf` on Python numbers, which compare exactly with each other."""
    present = cells.notna().to_numpy(dtype=bool)
    values = python_numbers(cells.to_numpy(dtype=object)[present])
    op, negated = direction(leaf)
    hit = np.zeros(len(cells), dtype=bool)
    hit[present] = reduce(operator.or_, [_plain(COMPARE[op](values, x)) for x in wanted])
    return ~hit if negated else hit


def is_narrow_float(cells: Any) -> bool:
    """Whether a column holds floats of less than 64 bits."""
    dtype = getattr(cells, "dtype", None)
    return getattr(dtype, "kind", "") == "f" and getattr(dtype, "itemsize", 8) < 8


def narrow_float_leaf(cells: Any, leaf: Compare | InList) -> Any:
    """`leaf` at the precision of the column, so `rate in [0.1]` finds what `rate == 0.1` finds."""
    kind = np.dtype(f"f{cells.dtype.itemsize}").type
    with np.errstate(over="ignore"):
        wanted = [kind(value) for value in leaf_literals(leaf)]
    return tested(cells, wanted, leaf)


def is_wide_literal(value: object) -> bool:
    """Whether `value` is an integer that float64 may round."""
    return isinstance(value, int) and not isinstance(value, bool) and abs(value) > EXACT_FLOAT_INT


def is_wide(col: Any) -> bool:
    """Whether an integer column holds a value that float64 may round."""
    held = col.dropna()
    # Python ints: NumPy would compare a uint64 with a negative bound through float64.
    return len(held) > 0 and (
        int(held.min()) < -EXACT_FLOAT_INT or int(held.max()) > EXACT_FLOAT_INT
    )


def _normalized_bound(op: str, x: Any) -> tuple[str, int] | bool:
    """`v <op> x` for an integer `v` as `v <op2> B` on integers, or a constant for a non-blank `v`.

    A bound with a fraction is rounded toward the side that keeps the same integers (`v > 18.5` is
    `v >= 19`, `v <= 18.5` is `v <= 18`); an `==` with one is never true and `!=` always is. A
    bound beyond what a narrow column can hold decides every row the same way.
    """
    if x > EXACT_FLOAT_INT:  # above every narrow value
        return op in ("<", "<=", "!=")
    if x < -EXACT_FLOAT_INT:
        return op in (">", ">=", "!=")
    floor = math.floor(x)
    if floor == x:
        return op, floor
    if op in ("==", "!="):
        return op == "!="
    return (">=", floor + 1) if op in (">", ">=") else ("<=", floor)


def int_leaf(col: Any, node: Compare | InList, wide_col: bool) -> Any:
    """One comparison or membership test on an integer column, exact, as a plain bool array.

    A blank is `NaN`-style: only `!=` and `not in` select it. In-range columns are compared as
    integers where they are (nullable arrays through their own mask, no float64 copy); a column
    or an integer literal beyond 2**53 is compared as Python integers. A literal with a fraction
    counts as its float.
    """
    nums: list[Any] = list(leaf_literals(node))
    if wide_col or any(is_wide_literal(x) for x in nums):
        return _boxed_leaf(col, nums, node)
    if isinstance(node, InList):
        wanted = [int(x) for x in nums if abs(x) <= EXACT_FLOAT_INT and int(x) == x]
        hit = col.isin(wanted).to_numpy(dtype=bool)
        return ~hit if node.negated else hit
    op = FLIPPED[node.op] if node.literal_first else node.op
    bound = _normalized_bound(op, nums[0])
    return _narrow_leaf(col, bound, blank=op == "!=")


def _narrow_leaf(col: Any, bound: tuple[str, int] | bool, *, blank: bool) -> Any:
    """A normalized bound on an in-range column, with the answer `blank` for a blank row."""
    if isinstance(bound, bool):
        out = np.full(len(col), bound, dtype=bool)
        out[col.isna().to_numpy(dtype=bool)] = blank
        return out
    op, number = bound
    if not isinstance(col.dtype, np.dtype):
        return np.asarray(COMPARE[op](col, number).to_numpy(dtype=bool, na_value=blank))
    data = col.to_numpy()
    if data.dtype == np.uint64:
        data = data.astype(np.int64)
    return np.asarray(COMPARE[op](data, number), dtype=bool)


__all__ = [
    "COMPARE",
    "EXACT_FLOAT_INT",
    "FLIPPED",
    "LISTS",
    "as_leaf",
    "int_leaf",
    "is_narrow_float",
    "is_number",
    "is_wide",
    "is_wide_literal",
    "narrow_float_leaf",
    "python_number_leaf",
    "python_numbers",
    "tested",
]
