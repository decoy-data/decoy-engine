"""Integer ranges and exact integer arrays, built from the original Python ints.

pandas picks a column type from the values it is given, so one missing value beside an integer
gives `float64` and an integer past 2**53 is rounded. Every build here starts from the original
ints and a missing-value mask and never passes through a float. Errors are fixed text with a
reason token; a value never reaches one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import numpy as np
import pandas as pd
from pandas.api.types import infer_dtype

INT64_MIN: Final = -(2**63)
INT64_MAX: Final = 2**63 - 1
UINT64_MAX: Final = 2**64 - 1

# Each Arrow integer width has its own same-signedness nullable pandas dtype name.
_NULLABLE_NAME: Final[dict[str, str]] = {
    "int8": "Int8",
    "int16": "Int16",
    "int32": "Int32",
    "int64": "Int64",
    "uint8": "UInt8",
    "uint16": "UInt16",
    "uint32": "UInt32",
    "uint64": "UInt64",
}


class NotRepresentableError(ValueError):
    """The cells cannot be built as the asked type. The message is fixed text, never a cell."""


class IntRangeError(NotRepresentableError):
    """The ints fit neither int64 nor uint64 together. `reason` is a fixed token."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"integers outside one 64-bit domain ({reason})")
        self.reason = reason


def int_domain(lo: int, hi: int) -> str:
    """The one 64-bit domain that holds `lo..hi`: "int64" when it fits, else "uint64".

    Raises `IntRangeError` with reason `above_uint64`, `below_int64` or `no_shared_domain`.
    """
    if hi > UINT64_MAX:
        raise IntRangeError("above_uint64") from None
    if lo < INT64_MIN:
        raise IntRangeError("below_int64") from None
    if hi <= INT64_MAX:
        return "int64"
    if lo < 0:
        raise IntRangeError("no_shared_domain") from None
    return "uint64"


def missing_mask(cells: np.ndarray) -> np.ndarray:
    """True where an object array holds None, NaN or `pd.NA`."""
    return np.asarray(pd.isna(cells), dtype=bool)


def object_cells(values: Sequence[object] | np.ndarray) -> np.ndarray:
    """A one-dimensional object array of scalar cells (never nested; callers classify first).

    An object array passes through as it is."""
    if isinstance(values, np.ndarray):
        return values
    cells = np.empty(len(values), dtype=object)
    cells[:] = list(values)
    return cells


def nullable_int_array(
    cells: np.ndarray, mask: np.ndarray, domain: str
) -> pd.api.extensions.ExtensionArray:
    """The nullable array of `domain` ("int8" ... "uint64") from original cells and a mask."""
    data = cells.copy()
    data[mask] = 0
    try:
        built = data.astype(np.dtype(domain))
    except OverflowError:
        raise NotRepresentableError("integer outside the declared range") from None
    return pd.arrays.IntegerArray(built, mask)


def exact_int_array(values: Sequence[int | None]) -> pd.api.extensions.ExtensionArray:
    """A nullable `Int64` array when every int fits it, else `UInt64`.

    Raises `IntRangeError` when the ints fit neither one array.
    """
    cells = object_cells(values)
    mask = missing_mask(cells)
    kept = cells[~mask]
    if len(kept):
        domain = int_domain(int(min(kept)), int(max(kept)))
    else:
        domain = "int64"
    return nullable_int_array(cells, mask, domain)


def nullable_name(arrow_type_name: str) -> str | None:
    """The pandas nullable dtype name for an Arrow integer type name, else None."""
    return _NULLABLE_NAME.get(arrow_type_name)


def float_exact(value: int) -> bool:
    """True when `value` survives a trip through `float` (compared as Python ints)."""
    try:
        return int(float(value)) == value
    except OverflowError:
        return False


def inexact_object_cells(values: Sequence[object] | np.ndarray) -> bool:
    """True when `values` (original cells) hold numbers no single Arrow type keeps exactly.

    Two shapes: integers beside a float where an integer is not exact as a float, and integers
    that fit neither int64 nor uint64 together. Any other cell kind is not this check's concern.
    """
    kind = infer_dtype(values, skipna=True)
    if kind not in {"integer", "mixed-integer-float"}:
        return False
    cells = object_cells(values)
    ints = [
        int(v)
        for v in cells[~missing_mask(cells)]
        if isinstance(v, (int, np.integer)) and not isinstance(v, bool)
    ]
    if not ints:
        return False
    if kind == "mixed-integer-float":
        return not all(float_exact(v) for v in ints)
    try:
        int_domain(min(ints), max(ints))
    except IntRangeError:
        return True
    return False
