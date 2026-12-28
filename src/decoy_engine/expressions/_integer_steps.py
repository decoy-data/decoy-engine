"""Whole numbers in a transform expression are calculated exactly.

pandas keeps the storage type of a nullable column (`Int8 + 1` stays 8 bits), and numexpr reads
uint64 as int64 and wraps inside `%`; neither reports a result that does not fit. So a part that
holds whole numbers only is calculated here, and never by them. From the smallest and largest value
of each column follows the range of every step (interval arithmetic, Moore 1966). When no step can
leave int64, the part is calculated with NumPy's int64, else with Python integers, which have no
limit, and its result must fit a 64-bit type.
"""

from __future__ import annotations

import ast
import itertools
import operator
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from decoy_engine.contracts.value_kind import integer_column

Range = tuple[int, int]

_LOWEST, _HIGHEST = -(2**63), 2**63 - 1
_HIGHEST_UNSIGNED = 2**64 - 1
_MOST_POWER = 64  # any whole number but -1, 0 and 1 leaves 64 bits with it
_PYTHON = np.dtype(object)
_MOST_BITS = 4096  # of a power inside a part; a larger one is refused before it is calculated

_STEPS: Mapping[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def _is_integer(column: Any) -> bool:
    return getattr(getattr(column, "dtype", None), "kind", "") in ("i", "u")


class IntegerParts:
    """The whole-number columns of one expression, by the name each has in its tree."""

    def __init__(self, columns: Mapping[str, Any]) -> None:
        self._columns = {name: c for name, c in columns.items() if _is_integer(c)}
        self._ranges: dict[str, Range] = {}

    def _held(self, name: str) -> Range:
        if name not in self._ranges:
            column = self._columns[name]
            blank = bool(column.isna().all())
            self._ranges[name] = (0, 0) if blank else (int(column.min()), int(column.max()))
        return self._ranges[name]

    def widened(self, name: str, column: Any) -> Any:
        """`column` in the 64-bit type a calculation needs; one of no whole numbers unchanged."""
        if name not in self._columns:
            return column
        if self._held(name)[1] > _HIGHEST:
            return column.astype("UInt64")  # numexpr has no unsigned type; pandas reads this one
        return column.astype("int64" if isinstance(column.dtype, np.dtype) else "Int64")

    def calculated(self, node: ast.expr) -> Any:
        """The exact result of `node`, or None when it does not calculate with whole numbers only.
        A row where a value it reads is missing has none. A result that fits no 64-bit type is an
        OverflowError."""
        names = list(dict.fromkeys(n.id for n in ast.walk(node) if isinstance(n, ast.Name)))
        if not names or not self._whole(node):
            return None
        fits = self._range(node) is not None
        read = [self._columns[name] for name in names]
        present = ~np.logical_or.reduce([column.isna().to_numpy() for column in read])
        cells = {
            name: _python_integers(column[present])
            if not fits
            else column[present].to_numpy("int64")
            for name, column in zip(names, read, strict=True)
        }
        with np.errstate(divide="ignore"):  # a division by zero gives 0, as in the evaluator
            answers = _value(node, cells)
        low, high = (min(answers), max(answers)) if len(answers) and not fits else (0, 0)
        if low < _LOWEST or high > (_HIGHEST if low < 0 else _HIGHEST_UNSIGNED):
            raise OverflowError("a whole number does not fit 64 bits")
        kind = "uint64" if high > _HIGHEST else "int64"
        return integer_column(answers.astype(kind), present, read[0].index)

    def _whole(self, node: ast.expr) -> bool:
        """Whether `node` calculates with whole numbers only, so its result is one."""
        if isinstance(node, ast.Name):
            return node.id in self._columns
        if isinstance(node, ast.Constant):
            return isinstance(node.value, int) and not isinstance(node.value, bool)
        if isinstance(node, ast.UnaryOp):
            return isinstance(node.op, (ast.USub, ast.UAdd)) and self._whole(node.operand)
        if not (isinstance(node, ast.BinOp) and type(node.op) in _STEPS):
            return False
        if not (self._whole(node.left) and self._whole(node.right)):
            return False
        if not isinstance(node.op, ast.Pow) or _reads_a_column(node):
            return True
        power = self._range(node.right)
        return power is None or power[0] >= 0  # `2 ** -1` is a fraction

    def _range(self, node: ast.expr) -> Range | None:
        """The range of `node`, or None when it or a step inside it can leave int64."""
        found = self._bounds(node)
        return found if found and found[0] >= _LOWEST and found[1] <= _HIGHEST else None

    def _bounds(self, node: ast.expr) -> Range | None:
        if isinstance(node, ast.Name):
            return self._held(node.id)
        if isinstance(node, ast.UnaryOp):
            inner = self._range(node.operand)
            return (-inner[1], -inner[0]) if inner and isinstance(node.op, ast.USub) else inner
        if not isinstance(node, ast.BinOp):
            value = ast.literal_eval(node)
            return value, value
        left, right = self._range(node.left), self._range(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, (ast.FloorDiv, ast.Mod)):
            most = max(map(abs, left if isinstance(node.op, ast.FloorDiv) else right))
            return -most, most
        if isinstance(node.op, ast.Pow):
            if right[0] < 0:
                return None
            most = max(1, max(map(abs, left)) ** min(right[1], _MOST_POWER))
            return -most, most
        step = _STEPS[type(node.op)]
        corners = [step(x, y) for x, y in itertools.product(left, right)]
        return min(corners), max(corners)


def _reads_a_column(node: ast.expr) -> bool:
    return any(isinstance(n, ast.Name) for n in ast.walk(node))


def _python_integers(column: Any) -> np.ndarray:
    out = np.empty(len(column), dtype=_PYTHON)
    out[:] = [int(cell) for cell in column]
    return out


def _value(node: ast.expr, cells: Mapping[str, np.ndarray]) -> Any:
    """The part `node` over the arrays of its columns; a literal stays a Python integer."""
    if isinstance(node, ast.Name):
        return cells[node.id]
    if isinstance(node, ast.UnaryOp):
        inner = _value(node.operand, cells)
        return -inner if isinstance(node.op, ast.USub) else inner
    if not isinstance(node, ast.BinOp):
        return ast.literal_eval(node)
    left, right = _value(node.left, cells), _value(node.right, cells)
    exact = any(getattr(side, "dtype", _PYTHON) == _PYTHON for side in (left, right))
    if isinstance(node.op, ast.Pow) and exact:
        for base, power in np.broadcast(np.asarray(left, object), np.asarray(right, object)):
            if power < 0:
                raise ValueError("a whole number to a negative power is a fraction")
            if abs(base) > 1 and base.bit_length() * power > _MOST_BITS:
                raise OverflowError("a power does not fit 64 bits")
    return _STEPS[type(node.op)](left, right)
