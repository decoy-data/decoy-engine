"""Exact built-in types for the model's inputs, so the constructor and the reader agree.

The wire reader accepts only built-in `int`, `float` and `str`. A numpy scalar, an `IntEnum` or a
`str` subclass would pass a looser constructor check and then fail to reload, so the constructor
converts each input to the built-in type first and the one validator then judges the result. A
value that changes in the conversion (a `longdouble` that rounds, a `Fraction`) is returned
unchanged and the validator refuses it by type. `bool` is never converted.
"""

from __future__ import annotations

import math
import numbers
import operator
from typing import Any

import numpy as np


def _is_bool(value: object) -> bool:
    return isinstance(value, (bool, np.bool_))


def exact_int(value: Any) -> Any:
    """`int(value)` for anything with an integer index, else `value` unchanged."""
    if _is_bool(value):
        return value
    try:
        return operator.index(value)
    except TypeError:
        return value


def exact_number(value: Any) -> Any:
    """A built-in `int` or `float` equal to `value`, else `value` unchanged."""
    if _is_bool(value):
        return value
    converted = exact_int(value)
    if type(converted) is int:
        return converted
    if isinstance(value, numbers.Real):
        as_float = float(value)
        if as_float == value or math.isnan(as_float):
            return as_float
    return value


def exact_str(value: Any) -> Any:
    """A built-in `str` with the same code points, else `value` unchanged."""
    if isinstance(value, str) and type(value) is not str:
        return value.encode("utf-8", "surrogatepass").decode("utf-8", "surrogatepass")
    return value


def exact_seq(values: Any, convert: Any) -> Any:
    """A tuple of `convert(item)` for a list or tuple, else `values` unchanged."""
    if isinstance(values, (list, tuple)):
        return tuple(convert(item) for item in values)
    return values


def exact_pair(entry: Any) -> Any:
    """A `(label, count)` entry with a built-in label and count."""
    if isinstance(entry, (list, tuple)) and len(entry) == 2:
        return (exact_str(entry[0]), exact_int(entry[1]))
    return entry
