"""The one reading of a single cell as null, exact integer or integer that fits a column's dtype.

A leaf of the work-order package (it imports no sibling). The exact-integer sources read cells
through it; building a column from produced cells is `internal.exact_values.produced_array`.
"""

from __future__ import annotations

from typing import Any, TypeGuard

import numpy as np
import pandas as pd


def is_missing(value: object) -> bool:
    """A null cell: None, `pd.NA` or a float NaN."""
    return value is None or value is pd.NA or (isinstance(value, float) and value != value)


def is_exact_int(value: object) -> TypeGuard[int | np.integer[Any]]:
    """An integer scalar that is not a bool (`True` is an `int` to Python, not to a column)."""
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def fits_integer_dtype(value: object, dtype: Any) -> bool:
    """Whether `value` is an integer scalar (not a bool) inside the nullable integer `dtype`.

    The bounds compare as Python integers, so nothing is cast before it is known to fit."""
    if not is_exact_int(value):
        return False
    info = np.iinfo(dtype.numpy_dtype)
    return int(info.min) <= int(value) <= int(info.max)
