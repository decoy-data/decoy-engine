"""Arrow typed comparison helpers for `cell_identity`: which columns have an exact typed
comparator, the common type two arrays share, and the valid-value mask."""

from __future__ import annotations

import importlib
from typing import Any, TypeAlias

import numpy as np
import pandas as pd
import pyarrow as pa

pc: Any = importlib.import_module("pyarrow.compute")
Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray

__all__ = ["common_pair", "typed_array", "valid_mask"]


_FAST = (
    pa.types.is_integer,
    pa.types.is_floating,
    pa.types.is_boolean,
    pa.types.is_string,
    pa.types.is_large_string,
    pa.types.is_timestamp,
    pa.types.is_duration,
    pa.types.is_date32,
    # Python scalars of these overflow past year 9999 or drop nanoseconds; the kernels do neither.
    pa.types.is_date64,
    pa.types.is_time32,
    pa.types.is_time64,
)


def typed_array(column: Column) -> pa.Array | None:
    """`column` as one Arrow array when its type has an exact typed comparator, else None."""
    if isinstance(column, pd.Series):
        dtype = column.dtype
        if isinstance(dtype, pd.CategoricalDtype):
            return None
        if isinstance(dtype, np.dtype) and (
            dtype.kind not in "biufmM" or (dtype.kind == "f" and dtype.itemsize > 8)
        ):
            return None
        try:
            column = pa.array(column, from_pandas=True)
        except (pa.ArrowException, TypeError, ValueError):
            return None
    if isinstance(column, pa.ChunkedArray):
        column = column.combine_chunks()
    return column if any(fast(column.type) for fast in _FAST) else None


_FINER = ("s", "ms", "us", "ns")


def common_pair(a: pa.Array, b: pa.Array) -> tuple[pa.Array, pa.Array] | None:
    """Both arrays in one type that keeps every value exact, or None to take the scalar path."""
    ta, tb = a.type, b.type
    try:
        if ta == tb:
            return a, b
        if pa.types.is_integer(ta) and pa.types.is_integer(tb):
            return pc.cast(a, pa.int64()), pc.cast(b, pa.int64())
        if pa.types.is_floating(ta) and pa.types.is_floating(tb):
            return pc.cast(a, pa.float64()), pc.cast(b, pa.float64())
        text = (pa.types.is_string, pa.types.is_large_string)
        if any(t(ta) for t in text) and any(t(tb) for t in text):
            return pc.cast(a, pa.large_string()), pc.cast(b, pa.large_string())
        for same in (pa.types.is_timestamp, pa.types.is_duration):
            if same(ta) and same(tb):
                if pa.types.is_timestamp(ta) and (ta.tz is None) != (tb.tz is None):
                    return None  # aware against naive: the scalar rule decides
                unit = max(ta.unit, tb.unit, key=_FINER.index)
                target = (
                    pa.timestamp(unit, ta.tz)
                    if same is pa.types.is_timestamp
                    else pa.duration(unit)
                )
                # A safe cast refuses a value its target unit cannot hold.
                return pc.cast(a, target, safe=True), pc.cast(b, target, safe=True)
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        return None
    return None


def valid_mask(array: pa.Array) -> pa.Array:
    valid = pc.is_valid(array)
    if pa.types.is_floating(array.type):
        # A valid NaN is a null too, as pandas reads it.
        valid = pc.and_(valid, pc.invert(pc.fill_null(pc.is_nan(array), False)))
    return valid
