"""Which shortcuts the own-value draw may take, held beside the identity authority.

The draw checks one row per code and skips cell and label pairs that cannot match. Each is a
claim about `own_value_rows`, so each applies only to an entry on an explicit list here, and a
sentry pins both lists and proves every entry. Anything not listed gets one code per row and is
compared with every label. A new entry needs a new sentry row.

Stored-bits fact: two rows of one column that have one declared type and the same stored bits (or
the same dictionary index) are read as the same cell, so they get the same answer.
Clause mirror: for the exact types in `PAIR_TYPES`, `join_keys` is built from the same clauses the
two checks use, so every pair the authority calls the same shares a key.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from typing import Any, TypeAlias

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.internal.cell_atoms import (
    CellNotComparableError,
    is_null,
    numeral_exact,
)
from decoy_engine.internal.cell_identity import _candidates, _form, read_cells
from decoy_engine.internal.cell_text import UnreadableCellError, cell_text

__all__ = [
    "PAIR_TYPES",
    "SHARED_SOURCES",
    "RowCodes",
    "cell_key",
    "join_keys",
    "row_codes",
]

# Sources whose equal codes mean equal cells. Each name is proven by the sentry.
SHARED_SOURCES: tuple[str, ...] = (
    "arrow-dictionary",
    "arrow-integer",
    "arrow-boolean",
    "arrow-string",
    "arrow-date32",
    "arrow-timestamp",
    "arrow-decimal128",
    "arrow-float32",
    "arrow-float64",
    "pandas-category",
    "pandas-numpy-b-i-u-M-f",
    "pandas-datetimetz",
    "pandas-arrowdtype",
    "pandas-object-one-exact-type-str-int-bool",
)
# Exact types whose join keys are proven to cover every pair the authority calls the same.
PAIR_TYPES: tuple[str, ...] = (
    "str",
    "int",
    "bool",
    "numpy.bool_",
    "numpy.int8",
    "numpy.int16",
    "numpy.int32",
    "numpy.int64",
    "numpy.uint8",
    "numpy.uint16",
    "numpy.uint32",
    "numpy.uint64",
)
_PAIR = {
    str,
    int,
    bool,
    np.bool_,
    np.int8,
    np.int16,
    np.int32,
    np.int64,
    np.uint8,
    np.uint16,
    np.uint32,
    np.uint64,
}
_OBJECT_TYPES = (str, int, bool)
_Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray


@dataclass(frozen=True)
class RowCodes:
    """`codes`: one compact code per row. `first_row`: the first row of each code. `cells`: the
    distinct cells as the authority reads them, by code."""

    codes: np.ndarray[Any, Any]
    first_row: np.ndarray[Any, Any]
    cells: list[object]


def _arrow_codes(array: pa.Array) -> np.ndarray[Any, Any] | None:
    kind = array.type
    if pa.types.is_dictionary(kind):
        raw = array.indices
    elif pa.types.is_floating(kind) and kind.bit_width in (32, 64):
        # The bits, so -0.0 and 0.0 (and NaN payloads) stay apart.
        raw = (
            array.view(pa.int32() if kind.bit_width == 32 else pa.int64())
            .dictionary_encode()
            .indices
        )
    elif (
        pa.types.is_integer(kind)
        or pa.types.is_boolean(kind)
        or pa.types.is_string(kind)
        or pa.types.is_large_string(kind)
        or pa.types.is_date32(kind)
        or pa.types.is_timestamp(kind)
        or pa.types.is_decimal128(kind)
    ):
        raw = array.dictionary_encode().indices
    else:
        return None
    return np.asarray(raw.to_numpy(zero_copy_only=False), dtype=np.int64)


def _pandas_codes(column: pd.Series) -> np.ndarray[Any, Any] | None:
    kind = column.dtype
    if isinstance(kind, pd.CategoricalDtype):
        return np.asarray(column.cat.codes, dtype=np.int64)
    if pd.api.types.is_object_dtype(kind) or isinstance(kind, pd.StringDtype):
        found = {type(c) for c in column.tolist()}
        if len(found) == 1 and found <= set(_OBJECT_TYPES):
            return np.asarray(pd.factorize(column)[0], dtype=np.int64)
        return None
    listed = isinstance(kind, (pd.DatetimeTZDtype, pd.ArrowDtype)) or (
        getattr(kind, "kind", "") in ("b", "i", "u", "M", "f") and kind.itemsize <= 8
    )
    if not listed:
        return None
    try:
        return _arrow_codes(pa.Array.from_pandas(column))
    except (pa.ArrowException, OverflowError, ValueError, TypeError):
        return None


def _shared(column: _Column) -> np.ndarray[Any, Any] | None:
    if isinstance(column, pa.ChunkedArray):
        column = column.combine_chunks()
    if isinstance(column, pa.Array):
        return _arrow_codes(column)
    return _pandas_codes(column)


def _has_null(column: _Column) -> bool:
    if isinstance(column, (pa.Array, pa.ChunkedArray)):
        return bool(column.null_count)
    if pd.api.types.is_object_dtype(column.dtype):
        return any(is_null(c) for c in column.tolist())
    return bool(column.isna().any())


def row_codes(column: _Column) -> RowCodes:
    """Compact codes for the rows of a non-null column. Rows share a code only on a listed source.

    Raises:
        ValueError: The column holds a null.
        UnreadableCellError: A cell the authority cannot read."""
    if _has_null(column):
        raise ValueError("keyed_slots: the source holds a null")
    raw = _shared(column)
    if raw is None:
        raw = np.arange(len(column), dtype=np.int64)
    _, first_row, codes = np.unique(raw, return_index=True, return_inverse=True)
    first_row = first_row.astype(np.int64)
    if isinstance(column, pd.Series):
        picked: _Column = column.iloc[first_row].reset_index(drop=True)
    elif isinstance(column, pa.ChunkedArray):
        picked = column.combine_chunks().take(pa.array(first_row))
    else:
        picked = column.take(pa.array(first_row))
    return RowCodes(codes.reshape(-1).astype(np.int64), first_row, read_cells(picked))


def cell_key(cell: object) -> Hashable | None:
    """A key under which two loose cells are the same cell, or None: never merge."""
    return (type(cell), cell) if type(cell) in _OBJECT_TYPES else None


def join_keys(cell: object) -> frozenset[Hashable] | None:
    """Keys such that two `PAIR_TYPES` cells the authority calls the same share one. None for any
    other type: compare it with every label."""
    if type(cell) not in _PAIR:
        return None
    try:
        text = cell_text(cell)
        keys: set[Hashable] = {("t", str(cell)), ("t", text)}
        try:
            number = float(cell)  # type: ignore[arg-type]
            if number == number:
                keys.add(("f", number))
        except (TypeError, ValueError, OverflowError):
            pass
        if isinstance(cell, str):
            exact = numeral_exact(text)
            if exact is not None:
                keys.add(("n", exact))
        else:
            form = _form(cell, set())
            exact_form = getattr(form, "exact", None)
            if exact_form is not None:
                keys.add(("n", exact_form))
            keys.update(("t", s) for s in _candidates(cell, form))
        return frozenset(keys)
    except (CellNotComparableError, UnreadableCellError, TypeError):
        return None
