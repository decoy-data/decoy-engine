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
be added or widened without a sentry row. Anything not on them is read whole, as the caller gave it:
no chunk is combined, no dictionary unified, no column converted.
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
from decoy_engine.internal.cell_text import UnreadableCellError, cell_text, fold_text
from decoy_engine.internal.pandas_compat import widened_type
from decoy_engine.internal.row_select import take_rows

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
    "exact_pairs",
    "has_null",
    "is_object_column",
    "join_keys",
    "lane_column",
    "null_mask",
    "row_codes",
]

Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
Ints: TypeAlias = "np.ndarray[Any, Any]"


@dataclass(frozen=True)
class Exact:
    """One kind of column whose rows may share a code. `accepts` tests an Arrow type (for
    `ARROW_EXACT`) or a pandas Series (for `PANDAS_EXACT`). `stored` returns a flat Arrow array
    of the stored values, so equal stored values mean equal cells for both leak checks."""

    name: str
    accepts: Callable[[Any], bool]
    stored: Callable[[Any], pa.Array]


def _itself(array: pa.Array) -> pa.Array:
    return array


def _bits(array: pa.Array) -> pa.Array:
    """The float's bits as an integer, so -0.0 and 0.0 and NaN payloads stay apart."""
    return array.view(pa.int32() if array.type.bit_width == 32 else pa.int64())


def _days(array: pa.Array) -> pa.Array:
    return array.view(pa.int32())


def _ticks(array: pa.Array) -> pa.Array:
    return array.view(pa.int64())


def _is_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind) or pa.types.is_large_string(kind))


def _is_float_32_64(kind: pa.DataType) -> bool:
    return bool(pa.types.is_floating(kind) and kind.bit_width in (32, 64))


ARROW_EXACT: tuple[Exact, ...] = (
    Exact("arrow-integer", pa.types.is_integer, _itself),
    Exact("arrow-boolean", pa.types.is_boolean, _itself),
    Exact("arrow-string", _is_text, _itself),
    Exact("arrow-decimal128", pa.types.is_decimal128, _itself),
    Exact("arrow-float", _is_float_32_64, _bits),
    Exact("arrow-date32", pa.types.is_date32, _days),
    Exact("arrow-timestamp", pa.types.is_timestamp, _ticks),
)


def _is_declared(column: pd.Series) -> bool:
    kind = column.dtype
    if isinstance(kind, pd.DatetimeTZDtype):
        ok = True
    else:
        ok = bool(
            isinstance(kind, np.dtype)
            and kind.kind in ("b", "i", "u", "M", "f")
            and kind.itemsize <= 8
            and (kind.kind != "f" or kind.itemsize in (4, 8))
        )
    return ok and widened_type(column) is None and not bool(column.isna().any())


def _declared_stored(column: pd.Series) -> pa.Array:
    kind = column.dtype
    if isinstance(kind, pd.DatetimeTZDtype) or kind.kind == "M":
        return pa.array(column.astype("int64").to_numpy())
    array = pa.array(column.to_numpy())
    return _bits(array) if kind.kind == "f" else array


def _is_all_exact_str(column: pd.Series) -> bool:
    if not (is_object_column(column) or isinstance(column.dtype, pd.StringDtype)):
        return False
    if widened_type(column) is not None:
        return False
    return all(type(c) is str for c in column.tolist())


def _dict_codes(column: pd.Series) -> pa.Array:
    """Codes by whole-string equality in a Python dict: no hash table that stops at a NUL."""
    seen: dict[str, int] = {}
    return pa.array(
        np.fromiter(
            (seen.setdefault(c, len(seen)) for c in column.tolist()),
            dtype=np.int64,
            count=len(column),
        )
    )


# A new name here widens the fast lane and requires explicit approval.
PANDAS_EXACT: tuple[Exact, ...] = (
    Exact("pandas-declared", _is_declared, _declared_stored),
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


def is_object_column(column: pd.Series) -> bool:
    """True only for the NumPy object dtype. `is_object_dtype` asks an Arrow extension dtype for
    its scalar type, which raises for string_view."""
    return isinstance(column.dtype, np.dtype) and column.dtype == object


def has_null(column: Column) -> bool:
    """True when any cell is null."""
    if isinstance(column, (pa.Array, pa.ChunkedArray)):
        return bool(column.null_count)
    return bool(null_mask(column).any())


def null_mask(column: pd.Series) -> np.ndarray:
    """One bool per cell, true where the cell is null.

    The one null predicate of a keyed draw: `has_null` is its `any()`, so a draw that picks the
    rows to key and the guard inside `keyed_slots` cannot disagree. An object column is read cell
    by cell with `is_null`, which also names a boxed null that `isna` misses."""
    if is_object_column(column):
        return np.asarray([is_null(c) for c in column.tolist()], dtype=bool)
    return np.asarray(column.isna().to_numpy(), dtype=bool)


def lane_column(column: Column) -> tuple[Column, pa.Array] | None:
    """The column as the lane may select from it, and its stored values. None off the allowlist:
    more than one chunk, a null, or a type that is not in the registries."""
    try:
        if isinstance(column, pa.ChunkedArray):
            if column.num_chunks != 1:
                return None
            column = column.chunk(0)
        if isinstance(column, pa.Array):
            entries = () if column.null_count else ARROW_EXACT
            entry = next((e for e in entries if e.accepts(column.type)), None)
        elif isinstance(column, pd.Series):
            entry = next((e for e in PANDAS_EXACT if e.accepts(column)), None)
        else:
            return None
        return None if entry is None else (column, entry.stored(column))
    except (pa.ArrowException, OverflowError, ValueError, TypeError):
        return None


def _codes(stored: pa.Array) -> Ints:
    """The only encoder in the own-value code. Input: a flat integer, boolean, text or decimal
    array from `lane_column`."""
    encoded = stored.dictionary_encode()
    return np.asarray(encoded.indices.to_numpy(zero_copy_only=False), dtype=np.int64)


@dataclass(frozen=True)
class Pairs:
    """One row per distinct (source code, drawn code) pair, taken from the two real columns, and
    `back`, the pair of each original row."""

    source: Column
    drawn: Column
    back: Ints


def exact_pairs(source: Column, drawn: Column) -> Pairs | None:
    """Distinct pairs of two real columns, or None unless both are on the allowlist."""
    left, right = lane_column(source), lane_column(drawn)
    if left is None or right is None or len(source) == 0:
        return None
    a, b = _codes(left[1]), _codes(right[1])
    joined = a * (int(b.max()) + 1) + b
    _, first, back = np.unique(joined, return_index=True, return_inverse=True)
    first = first.astype(np.int64)
    return Pairs(take_rows(left[0], first), take_rows(right[0], first), back.reshape(-1))


@dataclass(frozen=True)
class RowCodes:
    """`codes`: one compact code per row. `first_row`: the first row of each code. `cells`: the
    distinct cells as the authority reads them, by code. For candidate lookups only."""

    codes: Ints
    first_row: Ints
    cells: list[object]


def row_codes(column: Column) -> RowCodes:
    """Compact codes for the rows. Rows share a code only on the allowlist, or for an object cell
    whose `cell_key` says equal means the same cell; any other row has a code of its own and the
    column is read as it came."""
    found = lane_column(column)
    if found is not None:
        column, codes = found[0], _codes(found[1])
    elif isinstance(column, pd.Series) and is_object_column(column):
        n = len(column)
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
    else:
        n = len(column)
        every = np.arange(n, dtype=np.int64)
        return RowCodes(every, every, read_cells(column))
    _, first_row, back = np.unique(codes, return_index=True, return_inverse=True)
    first_row = first_row.astype(np.int64)
    return RowCodes(
        back.reshape(-1).astype(np.int64), first_row, read_cells(take_rows(column, first_row))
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
        keys: set[Hashable] = {("t", str(cell)), ("t", text), ("t", fold_text(text))}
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
            keys |= {("t", s) for s in _candidates(cell, form)}
        return frozenset(keys)
    except (CellNotComparableError, UnreadableCellError, TypeError):
        return None
