"""Exact built-in types for the model's inputs, so the constructor and the reader agree.

The wire reader accepts only built-in `int`, `float` and `str`. The constructor converts an
explicit allowlist of input types to those and passes everything else through unchanged, so the
one strict validator refuses it. The allowlist: built-in `int`, `float` and `str`; numpy
`np.integer` and `np.floating` scalars (never an `ndarray`, masked or not); `IntEnum` members for
integers; `str` subclasses for strings. No other type is ever handed to `int()`, `float()` or
`operator.index`. `bool` is not on the list.
"""

from __future__ import annotations

import math
from enum import IntEnum
from typing import Any

import numpy as np


def exact_int(value: Any) -> Any:
    """A built-in `int` for an `int`, `np.integer` or `IntEnum`, else `value` unchanged."""
    if type(value) is int:
        return value
    # `np.timedelta64` subclasses `np.integer`; only real integer dtypes are on the list.
    if isinstance(value, np.integer) and value.dtype.kind in "iu":
        return int(value)
    if isinstance(value, IntEnum):
        return int(value)
    return value


def exact_number(value: Any) -> Any:
    """A built-in `int` or `float` for an allowlisted number, else `value` unchanged. A
    `np.floating` that changes when it becomes a `float` (a `longdouble`) stays unchanged."""
    if type(value) is float:
        return value
    if isinstance(value, np.floating) and value.dtype.kind == "f":
        as_float = float(value)
        if as_float == value or math.isnan(as_float):
            return as_float
        return value
    return exact_int(value)


def exact_str(value: Any) -> Any:
    """A built-in `str` with the same code points for a `str` or a `str` subclass, else unchanged."""
    if type(value) is str:
        return value
    if isinstance(value, str):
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
