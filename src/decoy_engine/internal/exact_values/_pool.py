"""`pool_picks`: the values a pool sampler picked, as one exact frame column array.

A producer that samples from a pool hands the pool and a `sample` callable here instead of building
the column itself. The pool is classified once, as a whole, so the integer domain (`int64` or
`uint64`, nullable or not) belongs to the column and not to whichever entries one chunk happened to
pick. A pick never passes through a float, a pool null and a source null both stay missing, and a
pool that is not integers (text, floats, mixed or out of range) keeps the cells it always had.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from pandas.api.types import is_integer_dtype

from decoy_engine.internal.exact_values._frame import column_array, frame_values
from decoy_engine.internal.exact_values._ints import missing_mask


def pool_picks(
    pool_values: np.ndarray[Any, Any],
    sample: Callable[[np.ndarray[Any, Any]], Any],
    na_mask: np.ndarray[Any, Any] | None = None,
) -> np.ndarray[Any, Any] | pd.api.extensions.ExtensionArray:
    """The array to assign for the values `sample` picks from `pool_values`.

    `sample` receives the pool in the form its picks stay exact in (a typed integer array when the
    pool has no null; an object array with `pd.NA` for a null otherwise; the pool itself when it
    is not integers) and returns one pick per row, as an array or a Series. `na_mask` is True where
    the source cell was missing; that row is missing in the result.

    An integer pool gives a NumPy `int64` or `uint64` when no row is missing and the pool holds no
    null, and the nullable `Int64` or `UInt64` otherwise, however few nulls this call picks.
    """
    typed = frame_values(pool_values)
    if not is_integer_dtype(typed.dtype):
        return _plain_picks(sample(pool_values), na_mask)
    if isinstance(typed.dtype, np.dtype):
        domain, view, nullable = _wide(typed.dtype), typed.to_numpy(), False
    else:
        domain, nullable = _wide(np.dtype(typed.dtype.numpy_dtype)), True
        view = np.asarray(pool_values, dtype=object).copy()
        view[missing_mask(view)] = pd.NA
    picks = sample(view)
    raw = picks.to_numpy() if isinstance(picks, pd.Series) else np.asarray(picks)
    if raw.dtype.kind in "iu":
        data, mask = raw.astype(domain, copy=False), np.zeros(len(raw), dtype=bool)
    else:
        cells = raw.astype(object, copy=False)
        mask = missing_mask(cells)
        data = cells.copy()
        data[mask] = 0
        data = data.astype(domain)
    if na_mask is not None:
        mask = mask | na_mask
    if nullable or mask.any():
        return pd.arrays.IntegerArray(data, mask)
    return data


def _wide(dtype: np.dtype[Any]) -> np.dtype[Any]:
    """The 64-bit domain of a pool's integers: a narrow NumPy width (a provider's `int16` cell)
    widens, so the column is `int64` unless the pool needs `uint64`."""
    unsigned_64 = dtype.kind == "u" and dtype.itemsize == 8  # any byte order
    return np.dtype(np.uint64) if unsigned_64 else np.dtype(np.int64)


def _plain_picks(
    picks: Any, na_mask: np.ndarray[Any, Any] | None
) -> np.ndarray[Any, Any] | pd.api.extensions.ExtensionArray:
    """Picks from a pool that is not integers, as they were built before: None for a source null."""
    out = picks.tolist() if hasattr(picks, "tolist") else list(picks)
    if na_mask is not None:
        for i in np.flatnonzero(na_mask).tolist():
            out[i] = None
    return column_array(frame_values(out))
