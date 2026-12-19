"""One numeric model for derived values: scalar entry, bound parsing, clipping and the float edge.

The evaluator, the comparisons, the functions and the bounds see Python `int`, `float`, `bool`,
`str`, `None` and `Decimal`, never a NumPy integer or float. A NumPy scalar rounds a Python int
operand to its own width (NEP 50), so one mixed comparison changes a value. Each rule lives here
once: `evaluator_scalar` is the entry, `parse_bound` the one bound parser, `clip_exact` the one
clip, `float_edge` the one rounding-direction helper (the subset seed reuses it).

Conversion and policy are free functions (mutmut skips the bodies of decorated classes).
"""

from __future__ import annotations

import math
import re
from decimal import Decimal
from fractions import Fraction
from typing import Any

import numpy as np

from decoy_engine._safe_text import SafeText
from decoy_engine.internal.exact_values._ints import NotRepresentableError

_PLAIN = frozenset({int, float, str, bool, type(None)})


class _FloatText(float):
    """A Python float that renders as the NumPy scalar it came from.

    Comparisons and arithmetic use float semantics (exact against Python ints). Only `str`, `repr`
    and an empty-spec `format` look like the source scalar, so `concat` and list text keep the
    text the NumPy scalar gave. The value is the exact widening of the source cell, so the source
    scalar is rebuilt from it.
    """

    __slots__ = ()
    _source: type[np.floating[Any]]

    def __str__(self) -> str:
        return str(self._source(float(self)))

    def __repr__(self) -> str:
        return repr(self._source(float(self)))

    def __format__(self, spec: str) -> str:
        return str(self) if spec == "" else float.__format__(self, spec)


class Float32Text(_FloatText):
    """A binary32 cell widened to a double (exact) that renders as the `np.float32`."""

    __slots__ = ()
    _source = np.float32


class Float64Text(_FloatText):
    """A binary64 NumPy scalar or a result computed from one, rendered as the `np.float64`."""

    __slots__ = ()
    _source = np.float64


F32 = np.float32
_TEXT_TYPES = frozenset({Float32Text, Float64Text})
_NUMPY_FLOATS: dict[type, type[_FloatText]] = {np.float32: Float32Text, np.float64: Float64Text}


def evaluator_scalar(value: Any) -> Any:
    """The one entry for a cell the evaluator reads: Python for every NumPy integer, bool, binary32
    and binary64 scalar, anything else unchanged.

    NumPy `timedelta64` is an integer subclass and passes through before the integer check.
    """
    kind = type(value)
    if kind in _PLAIN:
        return value
    text = _NUMPY_FLOATS.get(kind)
    if text is not None:
        return text(value)
    if isinstance(value, (np.timedelta64, np.datetime64)):
        return value
    if isinstance(value, (np.integer, np.bool_)):
        return value.item()
    return value


def result_text(result: Any, left: Any, right: Any) -> Any:
    """`result`, a plain float computed from a NumPy-origin operand, wrapped to render as binary64.

    Any other result is returned as it is. The wrapper keeps the text of a NumPy-origin value in
    list and `concat` text, at the width the arithmetic ran at."""
    if type(result) is float and (type(left) in _TEXT_TYPES or type(right) in _TEXT_TYPES):
        return Float64Text(result)
    return result


def strip_text(value: Any, *, nested: bool = False) -> Any:
    """`value` with every render wrapper replaced by a plain value (lists and tuples too).

    A top-level wrapper becomes a plain float. Inside a list or tuple a `Float32Text` becomes the
    `np.float32` it came from, so Arrow still types the list's items as float32."""
    if isinstance(value, _FloatText):
        return F32(value) if nested and type(value) is Float32Text else float(value)
    if type(value) is list:
        return [strip_text(v, nested=True) for v in value]
    if type(value) is tuple:
        return tuple(strip_text(v, nested=True) for v in value)
    return value


def contains(needle: Any, haystack: Any) -> bool:
    """`needle in haystack`; a list, tuple or array is searched by Python equality on its cells.

    NumPy would compare a Python int with a float element at the element's width. Each element
    goes through the evaluator's one scalar entry first, so the comparison is exact."""
    if isinstance(haystack, (list, tuple, np.ndarray)):
        return any(item is needle or needle == evaluator_scalar(item) for item in haystack)
    return needle in haystack


def _is_real_float_pair(left: Any, right: Any) -> bool:
    """True for two real numbers (int, float, bool) with at least one float."""
    return (
        isinstance(left, (int, float))
        and isinstance(right, (int, float))
        and (isinstance(left, float) or isinstance(right, float))
    )


def divide(left: Any, right: Any, *, floor: bool) -> Any:
    """`left / right` or `left // right`.

    Two real numbers with at least one float divide at binary64 with the IEEE result NumPy gives,
    including a signed infinity or NaN for a zero divisor, whatever the operand order and whether
    a side is a literal or an intermediate result. Integers only keep Python's correctly rounded
    true division and its zero-divisor error. Anything else (Decimal, text, dates) uses the
    operator it always did and raises what it always raised.
    """
    if not _is_real_float_pair(left, right):
        return left // right if floor else left / right
    if right == 0:
        # The numerator's sign is read before any binary64 conversion: a 400-digit integer over
        # 0.0 is still a signed infinity.
        top = left if isinstance(left, float) else float((left > 0) - (left < 0))
        with np.errstate(all="ignore"):
            op = np.floor_divide if floor else np.true_divide
            quotient = float(op(np.float64(top), np.float64(right)))
    else:
        quotient = left // right if floor else left / right
    return result_text(quotient, left, right)


# ---- bounds ----------------------------------------------------------------------------------

Bound = int | float | Decimal

_INT_SYNTAX = re.compile(r"\s*[+-]?\d+(?:_\d+)*\s*")


class BoundSyntaxError(NotRepresentableError):
    """A bound is not a number. The message is fixed text: the bound never reaches it."""


def parse_bound(value: Any) -> Bound:
    """The one parse of a configured bound, without leaking it into an error.

    A builtin int stays exact. A string in integer syntax is an exact int (a float round trip
    would round it above 2**53); one the interpreter's digit limit rejects is invalid, never
    infinity. Any other string uses the legacy float syntax (`"1e3"`, `"inf"`, `"nan"`). A finite
    Decimal stays exact; Decimal infinity and NaN become the float ones. A bool is 1.0 or 0.0. A
    quiet NaN is an inactive endpoint.

    Raises:
        BoundSyntaxError: `value` is not a number. Fixed text, nothing chained.
    """
    failed = False
    parsed: Bound = 0
    try:
        parsed = _parse(value)
    except (ValueError, TypeError, OverflowError):
        failed = True
    if failed:
        raise BoundSyntaxError(SafeText.const("a bound must be a number")) from None
    return parsed


def _parse(value: Any) -> Bound:
    if type(value) is int:
        return value
    if isinstance(value, Decimal):
        if value.is_nan():
            return math.nan
        if value.is_infinite() or value.adjusted() > _EXP_CLAMP:
            # Past every float, and `int()` of it would build a huge integer.
            return -math.inf if value.is_signed() else math.inf
        return value
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, str) and _INT_SYNTAX.fullmatch(value):
        return int(value)
    return float(value)


def is_active(bound: Bound | None) -> bool:
    """False for no bound and for a NaN one (a comparison with NaN selects nothing)."""
    return bound is not None and bound == bound  # a NaN is the one value unequal to itself


def bounds_inverted(low: Bound | None, high: Bound | None) -> bool:
    """True when both bounds are active and `low` is above `high` (compared exactly)."""
    return (
        low is not None
        and high is not None
        and is_active(low)
        and is_active(high)
        and bool(low > high)
    )


# ---- float edge ------------------------------------------------------------------------------

# |exponent| past every dtype's reach: Float64 tops out near 1e308 and its smallest subnormal is
# near 5e-324; polars Decimal holds 38 digits at scale <= 38.
_EXP_CLAMP = 400


def exact_bound(value: float | Decimal | int) -> Fraction:
    """`value` as an exact rational; a Decimal exponent is clamped first.

    Fraction(Decimal("1E+999999999")) builds a billion-digit integer. Any exponent beyond
    `_EXP_CLAMP` orders the same against every dtype value as 10**+-_EXP_CLAMP of the same sign,
    so the clamp changes no comparison.
    """
    if isinstance(value, Decimal) and value and abs(value.adjusted()) > _EXP_CLAMP:
        sign = -1 if value.is_signed() else 1
        if value.adjusted() > 0:
            return Fraction(sign * 10**_EXP_CLAMP)
        return Fraction(sign, 10**_EXP_CLAMP)
    return Fraction(value)


def float_edge(bound: Fraction, ftype: type[np.floating[Any]], *, down: bool) -> float:
    """The largest dtype float <= `bound` (`down`), else the smallest >= it.

    Infinity is a dtype value, so a bound beyond the finite range lands on the largest finite
    value or on an infinity, which keeps the comparison exact for infinite column values too.
    """
    with np.errstate(over="ignore"):
        try:
            f = ftype(float(bound))
        except OverflowError:
            f = ftype(math.inf if bound > 0 else -math.inf)

    def ok(x: np.floating[Any]) -> bool:
        if math.isinf(x):
            return bool(x < 0) if down else bool(x > 0)
        return Fraction(float(x)) <= bound if down else Fraction(float(x)) >= bound

    step = ftype(-math.inf if down else math.inf)
    while not ok(f):
        f = np.nextafter(f, step)
    return float(f)


# ---- clipping --------------------------------------------------------------------------------


def clip_exact(value: Any, low: Bound | None, high: Bound | None) -> Any:
    """`value` clipped to `[low, high]` without rounding anything it does not have to.

    An in-range value comes back as it is. A bool, a non-number and a Decimal result pass through.
    An int clipped to an integral endpoint is that exact int. A float is clipped to the float
    nearest the endpoint inside the interval, at its own width (binary32 for a `Float32Text`).
    A fractional endpoint on an int gives the float endpoint, as it always has.

    Raises:
        NotRepresentableError: no float of the value's width lies inside the interval.
        OverflowError: an int is clipped to an infinite endpoint (there is no int for it).
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if is_active(low) and value < low:  # type: ignore[operator]
        return _clipped(value, low, high, is_max=False)  # type: ignore[arg-type]
    if is_active(high) and value > high:  # type: ignore[operator]
        return _clipped(value, high, low, is_max=True)  # type: ignore[arg-type]
    return value


def _clipped(value: int | float, bound: Bound, other: Bound | None, *, is_max: bool) -> Any:
    if isinstance(value, int):
        return _int_result(bound, other, is_max=is_max)
    kind = type(value)
    ftype = np.float32 if kind is Float32Text else np.float64
    if isinstance(bound, float) and _exact_at(bound, ftype):
        edge = bound  # exact at this width; keeps a signed zero
    else:
        edge = _inward(bound, ftype, other, is_max=is_max)
    return kind(edge) if kind in _TEXT_TYPES else edge


def _exact_at(bound: float, ftype: type[np.floating[Any]]) -> bool:
    """True when `bound` is a value of `ftype` (infinity counts)."""
    with np.errstate(over="ignore"):
        return math.isinf(bound) or float(ftype(bound)) == bound


def _int_result(bound: Bound, other: Bound | None, *, is_max: bool) -> int | float:
    if isinstance(bound, int):
        return bound
    if isinstance(bound, float):
        if math.isinf(bound):
            raise OverflowError("an int has no value for an infinite bound")
        return int(bound) if bound == int(bound) else bound
    if bound == bound.to_integral_value():
        return int(bound)
    return _inward(bound, np.float64, other, is_max=is_max)


def _inward(
    bound: Bound, ftype: type[np.floating[Any]], other: Bound | None, *, is_max: bool
) -> float:
    """The float of `ftype` nearest `bound` on the side inside the interval.

    The float must also respect the other bound, or no value of the width lies in the interval."""
    edge = float_edge(exact_bound(bound), ftype, down=is_max)
    if is_active(other) and (edge < other if is_max else edge > other):  # type: ignore[operator]
        raise NotRepresentableError(
            SafeText.const("no value of the result type lies in the bounds")
        )
    return edge
