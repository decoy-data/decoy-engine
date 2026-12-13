"""Exact row codes and candidate keys for the own-value draw, beside the identity authority.

Two jobs, kept apart:

* `exact_pairs` is a speed lane inside `own_value_rows`. It checks one row per distinct pair of
  codes, so it runs only when both real columns have one declared element type, where a cell
  reads the same alone, in a row subset and in the whole column. Codes come from the stored
  value, never from Python equality of rich objects.
* `row_codes` and `join_keys` only pick candidates for the draw. A wrong candidate can cause a
  refusal or a slower run; the draw clears every row with one call to `own_value_rows` on the
  delivered column afterwards.

The registries below are the dispatch tables. The sentry reads names from them, so an entry cannot
be added or widened without a sentry row.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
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
from decoy_engine.internal.pandas_compat import unwidened

__all__ = [
    "ARROW_EXACT",
    "EXACT_NAMES",
    "KEY_TYPES",
    "PAIR_TYPES",
    "PANDAS_EXACT",
    "Exact",
    "Pairs",
    "RowCodes",
    "cell_key",
    "exact_codes",
    "exact_pairs",
    "has_null",
    "join_keys",
    "row_codes",
]

Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
Ints: TypeAlias = "np.ndarray[Any, Any]"


@dataclass(frozen=True)
class Exact:
    """One kind of column whose rows may share a code. `accepts` tests an Arrow type (for
    `ARROW_EXACT`) or a pandas Series (for `PANDAS_EXACT`). `raw` returns the stored values, so
    equal raw values mean equal stored cells."""

    name: str
    accepts: Callable[[Any], bool]
    raw: Callable[[Any], Any]


def _one_array(column: Any) -> pa.Array:
    """The one way into the Arrow encoders: a chunked column becomes one array."""
    return column.combine_chunks() if isinstance(column, pa.ChunkedArray) else column


def _itself(array: pa.Array) -> pa.Array:
    return array


def _indices(array: pa.Array) -> pa.Array:
    return array.indices


def _bits(array: pa.Array) -> pa.Array:
    """The float's bits as an integer, so -0.0 and 0.0 and NaN payloads stay apart."""
    return array.view(pa.int32() if array.type.bit_width == 32 else pa.int64())


def _is_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))


def _is_float_32_64(kind: pa.DataType) -> bool:
    return bool(pa.types.is_floating(kind) and kind.bit_width in (32, 64))


ARROW_EXACT: tuple[Exact, ...] = (
    Exact("arrow-dictionary", pa.types.is_dictionary, _indices),
    Exact("arrow-integer", pa.types.is_integer, _itself),
    Exact("arrow-boolean", pa.types.is_boolean, _itself),
    Exact("arrow-string", _is_text, _itself),
    Exact("arrow-date32", pa.types.is_date32, _itself),
    Exact("arrow-timestamp", pa.types.is_timestamp, _itself),
    Exact("arrow-decimal128", pa.types.is_decimal128, _itself),
    Exact("arrow-float", _is_float_32_64, _bits),
)


def _is_category(column: pd.Series) -> bool:
    return isinstance(column.dtype, pd.CategoricalDtype)


def _category_codes(column: pd.Series) -> Ints:
    return np.asarray(column.cat.codes, dtype=np.int64)


def _is_declared(column: pd.Series) -> bool:
    kind = column.dtype
    if isinstance(kind, (pd.DatetimeTZDtype, pd.ArrowDtype)):
        return True
    return bool(getattr(kind, "kind", "") in ("b", "i", "u", "M", "f") and kind.itemsize <= 8)


def _declared_raw(column: pd.Series) -> pa.Array | None:
    array = _one_array(pa.Array.from_pandas(column))
    return _arrow_raw(array)


def _is_all_exact_str(column: pd.Series) -> bool:
    if not (pd.api.types.is_object_dtype(column.dtype) or isinstance(column.dtype, pd.StringDtype)):
        return False
    return all(type(c) is str for c in column.tolist())


def _dict_codes(column: pd.Series) -> Ints:
    """Codes by whole-string equality in a Python dict: no hash table that stops at a NUL."""
    seen: dict[str, int] = {}
    return np.fromiter(
        (seen.setdefault(c, len(seen)) for c in column.tolist()), dtype=np.int64, count=len(column)
    )


PANDAS_EXACT: tuple[Exact, ...] = (
    Exact("pandas-category", _is_category, _category_codes),
    Exact("pandas-declared", _is_declared, _declared_raw),
    Exact("pandas-object-text", _is_all_exact_str, _dict_codes),
)
EXACT_NAMES: tuple[str, ...] = tuple(e.name for e in (*ARROW_EXACT, *PANDAS_EXACT))
# Exact types whose join keys cover every pair the authority calls the same.
PAIR_TYPES: tuple[type, ...] = (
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
)
# Exact types whose value is a whole-cell key: equal means the same cell.
KEY_TYPES: tuple[type, ...] = (str, int, bool)


def _arrow_raw(array: pa.Array) -> pa.Array | None:
    for entry in ARROW_EXACT:
        if entry.accepts(array.type):
            return entry.raw(array)
    return None


def _codes(raw: Any) -> Ints:
    """Dense codes of raw stored values: the only dictionary encoding in the own-value code."""
    if isinstance(raw, np.ndarray):
        return raw
    encoded = _one_array(raw).dictionary_encode()
    return np.asarray(encoded.indices.to_numpy(zero_copy_only=False), dtype=np.int64)


def has_null(column: Column) -> bool:
    """True when any cell is null."""
    if isinstance(column, (pa.Array, pa.ChunkedArray)):
        return bool(column.null_count)
    if pd.api.types.is_object_dtype(column.dtype):
        return any(is_null(c) for c in column.tolist())
    return bool(column.isna().any())


def exact_codes(column: Column) -> tuple[Column, Ints | None]:
    """The column as the authority reads it, and exact codes for its rows, or None.

    None for any null, for a column with no registered element type, and when an encoder fails: a
    shortcut that cannot be computed is not taken."""
    column = unwidened(column)
    try:
        if has_null(column):
            return column, None
        if isinstance(column, (pa.Array, pa.ChunkedArray)):
            raw = _arrow_raw(_one_array(column))
        else:
            entry = next((e for e in PANDAS_EXACT if e.accepts(column)), None)
            raw = None if entry is None else entry.raw(column)
        if raw is None:
            return column, None
        codes = _codes(raw)
        if isinstance(column, pd.Series) and bool(np.any(codes < 0)):
            return column, None  # a missing category
        return column, codes
    except (pa.ArrowException, OverflowError, ValueError, TypeError, AttributeError):
        return column, None


def _rows_of(column: Column, rows: Ints) -> Column:
    if isinstance(column, pd.Series):
        return column.iloc[rows].reset_index(drop=True)
    return column.take(pa.array(rows))


@dataclass(frozen=True)
class Pairs:
    """One row per distinct (source code, drawn code) pair, taken from the two real columns, and
    `back`, the pair of each original row."""

    source: Column
    drawn: Column
    back: Ints


def exact_pairs(source: Column, drawn: Column) -> Pairs | None:
    """Distinct pairs of two real columns, or None unless both have exact codes."""
    if len(source) == 0:
        return None
    source, left = exact_codes(source)
    drawn, right = exact_codes(drawn)
    if left is None or right is None:
        return None
    _, a = np.unique(left, return_inverse=True)
    _, b = np.unique(right, return_inverse=True)
    width = int(b.max()) + 1
    joined = a.reshape(-1).astype(np.int64) * width + b.reshape(-1)
    _, first, back = np.unique(joined, return_index=True, return_inverse=True)
    rows = first.astype(np.int64)
    return Pairs(_rows_of(source, rows), _rows_of(drawn, rows), back.reshape(-1))


@dataclass(frozen=True)
class RowCodes:
    """`codes`: one compact code per row. `first_row`: the first row of each code. `cells`: the
    distinct cells as the authority reads them, by code. For candidate lookups only."""

    codes: Ints
    first_row: Ints
    cells: list[object]


def row_codes(column: Column) -> RowCodes:
    """Compact codes for the rows. Rows share a code only on an exact entry, or for an object cell
    whose `cell_key` says equal means the same cell; any other row has a code of its own."""
    column, codes = exact_codes(column)
    if codes is None:
        n = len(column)
        codes = np.arange(n, dtype=np.int64)
        if isinstance(column, pd.Series) and pd.api.types.is_object_dtype(column.dtype):
            seen: dict[Hashable, int] = {}
            fresh = iter(range(n, 2 * n))
            codes = np.fromiter(
                (
                    seen.setdefault(k, i) if (k := cell_key(c)) is not None else next(fresh)
                    for i, c in enumerate(column.tolist())
                ),
                dtype=np.int64,
                count=n,
            )
    _, first_row, back = np.unique(codes, return_index=True, return_inverse=True)
    first_row = first_row.astype(np.int64)
    return RowCodes(
        back.reshape(-1).astype(np.int64), first_row, read_cells(_rows_of(column, first_row))
    )


def cell_key(cell: object) -> Hashable | None:
    """A key under which two loose cells are the same cell, or None: never merge."""
    return (type(cell), cell) if type(cell) in KEY_TYPES else None


def join_keys(cell: object) -> frozenset[Hashable] | None:
    """Keys such that two `PAIR_TYPES` cells the authority calls the same share one. None for any
    other type: compare it with every label."""
    if type(cell) not in PAIR_TYPES:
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
