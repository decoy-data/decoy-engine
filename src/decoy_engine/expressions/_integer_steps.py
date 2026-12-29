"""Whole numbers in a transform expression are calculated exactly.

pandas keeps the storage type of a nullable column (`Int8 + 1` stays 8 bits), and numexpr reads
uint64 as int64 and wraps; neither reports a result that does not fit. So a part that calculates
with whole numbers only is calculated here, and never by them. What an operand holds decides it,
not how it is written: a column, a literal and the result of a call (`v.fillna(0)`) count alike.

From the smallest and largest value of each operand follows the range of every step (interval
arithmetic, Moore 1966). When no step can leave int64, the part is calculated with NumPy's int64,
else with Python integers, which have no limit, and its result must fit a 64-bit type.
"""

from __future__ import annotations

import ast
import itertools
import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import BOOL, integer_column, kind_of_values
from decoy_engine.expressions._exact_numbers import python_numbers

Range = tuple[int, int]

_LOWEST, _HIGHEST = -(2**63), 2**63 - 1
_HIGHEST_UNSIGNED = 2**64 - 1
_MOST_POWER = 64  # any whole number but -1, 0 and 1 leaves 64 bits with it
_MOST_BITS = 4096  # of a power inside a part; a larger one is refused before it is calculated

_STEPS: Mapping[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_DIVISIONS = (ast.FloorDiv, ast.Mod)


@dataclass(frozen=True)
class _Operand:
    """A column, a result or one number. `range` is None when it can leave int64."""

    value: Any
    range: Range | None


@dataclass(frozen=True)
class _Step:
    op: ast.operator
    left: _Operand | _Step
    right: _Operand | _Step
    range: Range | None


@dataclass(frozen=True)
class _Cells:
    """The numbers of a part, or its one number, and the rows that have one (None: all)."""

    values: Any
    present: np.ndarray | None = None


def _calculable(column: Any) -> Any:
    """`column`, but yes, no and blank as a type that calculates: pandas holds them as objects."""
    boxed = getattr(getattr(column, "dtype", None), "kind", "") == "O"
    return column.astype("boolean") if boxed and kind_of_values(column) == {BOOL} else column


def row_numbers(name: str, frame: Any) -> Any:
    """The rows of `frame` counted from 0, which the evaluator calls `index`; else None."""
    return frame.index.to_series() if name == "index" else None


def check_call(call: Callable[[dict[str, Any]], Any], read: dict[str, Any]) -> None:
    """An OverflowError when `call`, a method over the columns `read`, gives whole numbers that
    wrapped. A second call over floats has the size of the true result, though not each digit, and
    never wraps. So where that size is past int64 and the whole number is another, it wrapped."""
    if not any(_kind(column) in ("i", "u") for column in read.values()):
        return
    try:
        result = call(read)
    except ValueError:  # half of a chain (`v.rolling(2)`): the evaluator answers for the whole
        return
    if getattr(getattr(result, "dtype", None), "kind", "") not in ("i", "u"):
        return
    floats = {
        name: column.astype("float64" if isinstance(column.dtype, np.dtype) else "Float64")
        if _kind(column) in ("i", "u")
        else column
        for name, column in read.items()
    }
    size, whole = _as_floats(call(floats)), _as_floats(result)
    if size.shape == whole.shape:
        past = np.abs(size) >= 2.0**63
        if np.any(np.abs(size - whole)[past] > np.abs(size)[past] / 2):
            raise OverflowError("a whole number does not fit 64 bits")


def _as_floats(value: Any) -> np.ndarray:
    if hasattr(value, "to_numpy") and not isinstance(value.dtype, np.dtype):
        value = value.to_numpy(dtype="float64", na_value=np.nan)
    return np.asarray(value, dtype="float64")


def _kind(value: Any) -> str:
    if isinstance(value, (bool, np.bool_)):
        return "b"
    if isinstance(value, (int, np.integer)):
        return "i"
    return getattr(getattr(value, "dtype", None), "kind", "") if np.ndim(value) else ""


class IntegerParts:
    """The parts of one expression that calculate with whole numbers only. `columns` has each
    column by its name in the tree; `evaluated` gives the result of any other operand."""

    def __init__(
        self, columns: Mapping[str, Any], index: Any, evaluated: Callable[[ast.expr], Any]
    ) -> None:
        self._columns = {name: _calculable(column) for name, column in columns.items()}
        self._index = index
        self._evaluated = evaluated
        self._operands: dict[str, _Operand | None] = {}

    def widened(self, name: str, column: Any) -> Any:
        """`column` in the 64-bit type a calculation needs; one of no whole numbers unchanged."""
        whole = self._columns.get(name)
        if _kind(whole) not in ("i", "u"):
            return column
        column = whole  # an encoded column as the numbers it stands for
        held = self._operand(ast.Name(name, ast.Load()))
        if held is None or held.range is None:
            return column.astype("UInt64")  # numexpr has no unsigned type; pandas reads this one
        return column.astype("int64" if isinstance(column.dtype, np.dtype) else "Int64")

    def calculated(self, node: ast.expr) -> Any:
        """The exact result of `node`, or None when it does not calculate with whole numbers only.
        A row where a value it reads is missing has none. A result that fits no 64-bit type is an
        OverflowError, and a division by zero a ZeroDivisionError."""
        leaves = _leaves(node)
        # Alone, `~v` or `not v` is an operand and no calculation: the evaluator answers for it.
        if leaves is None or leaves[0] is node or not self._whole(leaves):
            return None
        part = self._part(node)
        if part is None:
            return None
        exact = part.range is None
        found = _calculated(part, exact=exact)
        held = found.values if found.present is None else found.values[found.present]
        if np.ndim(held) == 0:
            _fitting(held, held)
            return held
        if not exact or not len(held):
            kind = "int64"
        else:
            kind = _fitting(min(held), max(held))
        present = np.ones(len(held), dtype=bool) if found.present is None else found.present
        return integer_column(held.astype(kind), present, self._index)

    def _whole(self, leaves: list[ast.expr]) -> bool:
        """Whether each operand holds whole numbers or truth values, and one of them a number that
        a column decides. The cheap ones are asked first: a call is evaluated only then."""
        leaves = sorted(leaves, key=lambda n: not isinstance(n, (ast.Name, ast.Constant)))
        found = []
        for leaf in leaves:
            operand = self._operand(leaf)
            if operand is None:
                return False
            found.append(operand)
        reads = any(not isinstance(leaf, ast.Constant) for leaf in leaves)
        return reads and any(_kind(operand.value) != "b" for operand in found)

    def _operand(self, node: ast.expr) -> _Operand | None:
        """What stands at `node`, or None when it holds anything else than whole numbers."""
        key = ast.dump(node)
        if key not in self._operands:
            self._operands[key] = _held(self._value(node))
        return self._operands[key]

    def _value(self, node: ast.expr) -> Any:
        if isinstance(node, ast.Name):
            return self._columns.get(node.id)
        if isinstance(node, ast.Constant):
            return node.value
        return self._evaluated(node)

    def _part(self, node: ast.expr) -> _Operand | _Step | None:
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            inner = self._part(node.operand)
            if inner is None or isinstance(node.op, ast.UAdd):
                return inner
            zero = _Operand(0, (0, 0))
            return _Step(ast.Sub(), zero, inner, _bounds(ast.Sub(), zero.range, inner.range))
        if not (isinstance(node, ast.BinOp) and type(node.op) in _STEPS):
            return self._operand(node)
        left, right = self._part(node.left), self._part(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Pow) and all(_is_literal(side) for side in (left, right)):
            if right.range is not None and right.range[0] < 0:
                return None  # `2 ** -1` is a fraction
        return _Step(node.op, left, right, _bounds(node.op, left.range, right.range))


def _leaves(node: ast.expr) -> list[ast.expr] | None:
    """The operands of the calculation at `node`, or None when a step always gives a fraction or
    is none of whole numbers."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _leaves(node.operand)
    if not isinstance(node, ast.BinOp):
        return [node]
    if type(node.op) not in _STEPS:
        return None
    left, right = _leaves(node.left), _leaves(node.right)
    return None if left is None or right is None else left + right


def _is_literal(part: _Operand | _Step) -> bool:
    if isinstance(part, _Step):
        return _is_literal(part.left) and _is_literal(part.right)
    return np.ndim(part.value) == 0


def _held(value: Any) -> _Operand | None:
    kind = _kind(value)
    if kind not in ("b", "i", "u"):
        return None
    if np.ndim(value) == 0:
        low = high = int(value)
        return _Operand(bool(value) if kind == "b" else low, _inside((low, high)))
    if kind == "b":
        return _Operand(value, (0, 1))
    low, high = value.min(), value.max()
    blank = not len(value) or not isinstance(low, (int, np.integer))  # no row has a number
    return _Operand(value, (0, 0) if blank else _inside((int(low), int(high))))


def _inside(found: Range) -> Range | None:
    return found if found[0] >= _LOWEST and found[1] <= _HIGHEST else None


def _bounds(op: ast.operator, left: Range | None, right: Range | None) -> Range | None:
    """The range of one step, or None when it or an operand can leave int64."""
    if left is None or right is None:
        return None
    if isinstance(op, _DIVISIONS):
        most = max(map(abs, left if isinstance(op, ast.FloorDiv) else right))
        return _inside((-most, most))
    if isinstance(op, ast.Pow):
        if right[0] < 0:
            return None
        most = max(1, max(map(abs, left)) ** min(right[1], _MOST_POWER))
        return _inside((-most, most))
    corners = [_STEPS[type(op)](x, y) for x, y in itertools.product(left, right)]
    return _inside((min(corners), max(corners)))


def _fitting(low: int, high: int) -> str:
    """The 64-bit type that holds both numbers."""
    if low < _LOWEST or high > (_HIGHEST if low < 0 else _HIGHEST_UNSIGNED):
        raise OverflowError("a whole number does not fit 64 bits")
    return "uint64" if high > _HIGHEST else "int64"


def _cells(value: Any, *, exact: bool) -> _Cells:
    """The numbers of an operand, 0 where one is missing."""
    if np.ndim(value) == 0:
        return _Cells(int(value))
    present = None
    if not isinstance(value.dtype, np.dtype):
        blank = value.isna().to_numpy()
        present = ~blank if blank.any() else None
        value = value.fillna(False if value.dtype.kind == "b" else 0)
    kind = "uint64" if value.dtype.kind == "u" else "int64"
    values = np.asarray(value).astype(kind)
    return _Cells(python_numbers(values) if exact else values.astype("int64"), present)


def _calculated(part: _Operand | _Step, *, exact: bool) -> _Cells:
    """`part` over its operands, step by step. A step is made, and can be refused, only in the
    rows where both of its operands have a number."""
    if isinstance(part, _Operand):
        return _cells(part.value, exact=exact)
    left, right = _calculated(part.left, exact=exact), _calculated(part.right, exact=exact)
    masks = [side.present for side in (left, right) if side.present is not None]
    present = np.logical_and.reduce(masks) if masks else None
    x, y = (
        side.values if present is None or np.ndim(side.values) == 0 else side.values[present]
        for side in (left, right)
    )
    if isinstance(part.op, _DIVISIONS) and np.size(x) and np.any(np.equal(y, 0)):
        raise ZeroDivisionError("a whole number is divided by zero")
    if isinstance(part.op, ast.Pow) and exact:
        _check_powers(x, y)
    made = _STEPS[type(part.op)](x, y)
    if present is None:
        return _Cells(made)
    values = np.zeros(len(present), dtype=object if exact else "int64")
    values[present] = made
    return _Cells(values, present)


def _check_powers(bases: Any, powers: Any) -> None:
    for base, power in np.broadcast(np.asarray(bases, object), np.asarray(powers, object)):
        if power < 0:
            raise ValueError("a whole number to a negative power is a fraction")
        if abs(base) > 1 and base.bit_length() * power > _MOST_BITS:
            raise OverflowError("a power does not fit 64 bits")
