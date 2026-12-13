"""The one way own-value code selects rows from a column.

Each cell keeps its own chunk and its own dictionary. Nothing combines chunks or unifies
dictionaries, because that can merge cells the identity authority keeps apart (`[0.0]` and
`[-0.0]`) or fail on a valid column (index width).
"""

from __future__ import annotations

from typing import Any, TypeAlias

import numpy as np
import pandas as pd
import pyarrow as pa

__all__ = ["take_rows"]

Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
Ints: TypeAlias = "np.ndarray[Any, Any]"


def _flat_take(array: pa.Array, rows: Ints) -> pa.Array:
    """Arrow `take`, with a cast round trip for a view type, which has no take kernel."""
    index = pa.array(rows, pa.int64())
    try:
        return array.take(index)
    except pa.ArrowNotImplementedError:
        wide = pa.large_string() if pa.types.is_string_view(array.type) else None
        wide = pa.large_binary() if pa.types.is_binary_view(array.type) else wide
        if wide is None:
            raise
    return array.cast(wide).take(index).cast(array.type)


def take_rows(column: Column, rows: Ints) -> Column:
    """Rows of `column` in the order given, in the same representation: the same pandas dtype,
    name and attrs, or the same Arrow type. A chunked column gives a chunked column.

    Raises:
        IndexError: A row is out of range."""
    rows = np.asarray(rows, dtype=np.int64)
    if isinstance(column, pd.Series):
        if isinstance(column.dtype, pd.ArrowDtype):
            picked = take_rows(column.array.__arrow_array__(), rows)
            if isinstance(picked, pa.Array):
                picked = pa.chunked_array([picked])
            out = pd.Series(
                pd.arrays.ArrowExtensionArray(picked), name=column.name, dtype=column.dtype
            )
            out.attrs = dict(column.attrs)
            return out
        return column.iloc[rows].reset_index(drop=True)
    if isinstance(column, pa.Array):
        return _flat_take(column, rows)
    if rows.size == 0:
        return column.slice(0, 0)
    chunks = [c for c in column.chunks if len(c)]
    sizes = np.array([len(c) for c in chunks], dtype=np.int64)
    ends = np.cumsum(sizes)
    if rows.min() < 0 or rows.max() >= ends[-1]:
        raise IndexError("take_rows: a row is out of range")
    which = np.searchsorted(ends, rows, side="right")
    local = rows - (ends - sizes)[which]
    cut = np.flatnonzero(np.diff(which)) + 1
    pieces = [
        _flat_take(chunks[which[a]], local[a:b])
        for a, b in zip([0, *cut], [*cut, len(rows)], strict=True)
    ]
    return pa.chunked_array(pieces, type=column.type)
