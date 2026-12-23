"""Integer ranges and exact integer arrays, built from the original Python ints.

pandas picks a column type from the values it is given, so one missing value beside an integer
gives `float64` and an integer past 2**53 is rounded. Every build here starts from the original
ints and a missing-value mask and never passes through a float. Errors are fixed text with a
reason token; a value never reaches one.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

import numpy as np
import pandas as pd
from pandas.api.types import infer_dtype

from decoy_engine._safe_text import SafeText
from decoy_engine.errors import DecoyError

INT64_MIN: Final = -(2**63)
INT64_MAX: Final = 2**63 - 1
UINT64_MAX: Final = 2**64 - 1


class NotRepresentableError(DecoyError, ValueError):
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


def _astype_or_none(data: np.ndarray, dtype: np.dtype[Any]) -> np.ndarray | None:
    try:
        return data.astype(dtype)
    except OverflowError:
        return None


def nullable_int_array(
    cells: np.ndarray, mask: np.ndarray, domain: str
) -> pd.api.extensions.ExtensionArray:
    """The nullable array of `domain` ("int8" ... "uint64") from original cells and a mask."""
    data = cells.copy()
    data[mask] = 0
    built = _astype_or_none(data, np.dtype(domain))
    if built is None:
        raise NotRepresentableError(SafeText.const("integer outside the declared range"))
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


def float_exact(value: int) -> bool:
    """True when `value` survives a trip through `float` (compared as Python ints)."""
    try:
        return int(float(value)) == value
    except OverflowError:
        return False


def is_integer_cell(value: object) -> bool:
    """True for a Python or NumPy integer that is not a bool (the one integer classifier).

    NumPy makes `timedelta64` a subclass of `signedinteger`; only the integer kinds count.
    """
    if isinstance(value, np.integer):
        return value.dtype.kind in "iu"
    return isinstance(value, int) and not isinstance(value, bool)


def labels_keep_integers(results: Sequence[Any], labels: Sequence[Any]) -> bool:
    """True when every integer in `results` equals the label at its own position, exactly.

    `labels` are the categories pandas built from `results` (one label per result, same order).
    A float label keeps an integer only when both are the same number; float and int are compared
    as Python numbers, never through a float conversion of the integer. A non-integer result is
    not this check's concern.
    """
    if len(results) != len(labels):
        return False
    for result, label in zip(results, labels, strict=True):
        if not is_integer_cell(result):
            continue
        if isinstance(label, (float, np.floating)):
            if float(label) != int(result):
                return False
        elif not is_integer_cell(label) or int(label) != int(result):
            return False
    return True


def inexact_object_cells(values: Sequence[object] | np.ndarray) -> bool:
    """True when `values` (original cells) hold numbers no single Arrow type keeps exactly.

    Two shapes: integers beside a float where an integer is not exact as a float, and integers
    that fit neither int64 nor uint64 together. Any other cell kind is not this check's concern.
    """
    kind = infer_dtype(values, skipna=True)
    if kind not in {"integer", "mixed-integer-float"}:
        return False
    cells = object_cells(values)
    ints = [int(v) for v in cells[~missing_mask(cells)] if is_integer_cell(v)]
    if not ints:
        return False
    if kind == "mixed-integer-float":
        return not all(float_exact(v) for v in ints)
    try:
        int_domain(min(ints), max(ints))
    except IntRangeError:
        return True
    return False
