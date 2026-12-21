"""`frame_values`: original cells to one positional frame column, exact for every integer.

The conversion happens at the first step from original cells to a frame column, because a
wrapper around a column pandas already inferred cannot get the lost bits back. Cells are
classified before any numeric conversion, with one compiled pass (`infer_dtype`).
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
from pandas.api.types import infer_dtype, is_object_dtype

from decoy_engine._safe_text import SafeText
from decoy_engine.internal.exact_values._ints import (
    IntRangeError,
    NotRepresentableError,
    float_exact,
    inexact_object_cells,
    int_domain,
    missing_mask,
    nullable_int_array,
    object_cells,
)
from decoy_engine.internal.exact_values._scalars import (
    Float32Text,
    Float64Text,
    strip_text,
)


def frame_values(
    values: Sequence[Any] | np.ndarray | pd.Series, *, declared: Any = None
) -> pd.Series:
    """One frame column from `values`, with one entry per row and no float round trip for ints.

    - An already typed array or Series (any dtype but object) passes through with no scan and no
      copy. An object array or Series is a sequence of original cells, not proof of a type.
    - Integers (Python or NumPy, with None, NaN or `pd.NA` for missing) become numpy `int64`
      (or `uint64` past int64) when null-free and the nullable `Int64` or `UInt64` when a value
      is missing. Ints that fit no single 64-bit domain stay original object cells, so the
      assembler's checked conversion can refuse them.
    - Integers beside floats become `float64` only when every integer is exact as a float;
      otherwise the original object cells stay.
    - Every other kind (bool, text, nested, temporal, all-null) takes pandas' own inference.
    - A Series input keeps its index and name. `declared` is an Arrow integer type that binds the
      width and signedness; cells that do not fit it raise `NotRepresentableError`.
    """
    index, name = (values.index, values.name) if isinstance(values, pd.Series) else (None, None)
    if declared is None and not _is_cells(values):
        return values if isinstance(values, pd.Series) else pd.Series(values, copy=False)
    cells: Sequence[Any] | np.ndarray = (
        np.asarray(values, dtype=object) if isinstance(values, pd.Series) else values
    )
    if declared is None and len(cells) == 0:
        # What `df[column] = []` has always made: an empty float64 column (Arrow double).
        return pd.Series(np.empty(0, dtype=np.float64), index=index, name=name)
    if declared is None and not _may_hold_numbers(cells):
        return pd.Series(cells, index=index, name=name)
    exact = _exact_series(cells, declared, index, name)
    if exact is not None:
        return exact
    return pd.Series(cells, index=index, name=name)


def _may_hold_numbers(cells: Sequence[Any] | np.ndarray) -> bool:
    """False when the first cell proves pandas cannot infer a numeric column.

    pandas infers a numeric array only when every cell is a number or missing, so a first cell of
    any other kind (text, a list, a date) makes the result object or temporal with the original
    cells kept, and the classifying pass is skipped."""
    if len(cells) == 0:
        return False
    first = cells[0]
    return first is None or first is pd.NA or isinstance(first, (int, float, np.number))


def _is_cells(values: Sequence[Any] | np.ndarray | pd.Series) -> bool:
    """True for a plain sequence or an object-dtype array or Series (original cells)."""
    dtype = getattr(values, "dtype", None)
    return dtype is None or is_object_dtype(dtype)


def _exact_series(
    cells: Sequence[Any] | np.ndarray, declared: Any, index: Any, name: Any
) -> pd.Series | None:
    kind = infer_dtype(cells, skipna=True)
    if declared is not None:
        return _declared_series(cells, kind, declared, index, name)
    if kind == "integer":
        return _integer_series(cells, index, name)
    if kind == "mixed-integer-float" and not _floats_hold_every_int(cells):
        return pd.Series(object_cells(cells), index=index, name=name, dtype=object)
    return None


def _floats_hold_every_int(cells: Sequence[Any] | np.ndarray) -> bool:
    arr = object_cells(cells)
    return all(
        float_exact(int(v))
        for v in arr[~missing_mask(arr)]
        if isinstance(v, (int, np.integer)) and not isinstance(v, bool)
    )


def _integer_series(cells: Sequence[Any] | np.ndarray, index: Any, name: Any) -> pd.Series:
    # One compiled build, keeping the width of NumPy scalars (an int32 column stays int32). A
    # missing value, an integer outside int64 and uint64, or signed beside unsigned gives an
    # object or float array and falls through to the exact build below.
    try:
        built = np.asarray(cells)
    except (TypeError, ValueError, OverflowError):
        built = None
    if built is not None and built.dtype.kind in "iu":
        return pd.Series(built, index=index, name=name)
    if built is not None and built.dtype == object:
        # Cells in an object buffer keep one NumPy scalar width the way a list of them does.
        kinds = set(map(type, built))
        if len(kinds) == 1 and issubclass(next(iter(kinds)), np.integer):
            return pd.Series(built.astype(np.dtype(next(iter(kinds)))), index=index, name=name)
    arr = object_cells(cells)
    mask = missing_mask(arr)
    kept = arr[~mask]
    if not len(kept):
        return pd.Series(arr, index=index, name=name, dtype=object)
    try:
        domain = int_domain(int(min(kept)), int(max(kept)))
    except IntRangeError:
        return pd.Series(arr, index=index, name=name, dtype=object)
    if mask.any():
        return pd.Series(nullable_int_array(arr, mask, domain), index=index, name=name)
    return pd.Series(arr.astype(np.dtype(domain)), index=index, name=name)


def _declared_series(
    cells: Sequence[Any] | np.ndarray, kind: str, declared: Any, index: Any, name: Any
) -> pd.Series:
    bound = isinstance(declared, pa.DataType) and pa.types.is_integer(declared)
    if not bound:
        # Only integer declarations bind a build here; any other type takes inference.
        exact = _exact_series(cells, None, index, name)
        return exact if exact is not None else pd.Series(cells, index=index, name=name)
    if kind not in {"integer", "empty"}:
        raise NotRepresentableError(
            SafeText.const("cells are not integers for the declared type")
        ) from None
    arr = object_cells(cells)
    mask = missing_mask(arr)
    kept = arr[~mask]
    info = np.iinfo(np.dtype(str(declared)))
    if len(kept) and (int(min(kept)) < info.min or int(max(kept)) > info.max):
        raise NotRepresentableError(SafeText.const("integer outside the declared range")) from None
    return pd.Series(nullable_int_array(arr, mask, str(declared)), index=index, name=name)


_INT, _FLOAT, _STR, _NONE, _OTHER, _F32, _WRAPPED = 1, 2, 4, 8, 16, 32, 64
_KIND: dict[type, int] = {
    int: _INT,
    float: _FLOAT,
    str: _STR,
    type(None): _NONE,
    # A render wrapper (or a container that can hold one) is stripped before any build.
    Float32Text: _F32 | _WRAPPED,
    Float64Text: _FLOAT | _WRAPPED,
    list: _OTHER | _WRAPPED,
    tuple: _OTHER | _WRAPPED,
}


class CellColumn:
    """Original cells collected one at a time, classified as they arrive.

    A producer that already loops over rows (the derived handler) appends each result here, so the
    column kind is known when the loop ends and no second pass over the cells is needed. Only the
    exact Python types `int`, `float`, `str` and `None` are classified (a bool or a NumPy scalar
    counts as other); `series()` then builds directly for an all-int, all-float or all-text
    column and hands every other mix to `frame_values`, which owns every range and exactness rule.

    A `Float32Text` cell is a binary32 value widened to a double. A column whose cells are all
    `Float32Text` is built at binary32 (exact, the width a null-free float32 column always had); a
    column that also holds a missing or other cell is built from plain floats, as before. No
    render wrapper reaches a built column.
    """

    def __init__(self) -> None:
        self._cells: list[Any] = []
        self._seen = 0

    def append(self, value: Any) -> None:
        self._seen |= _KIND.get(type(value), _OTHER)
        self._cells.append(value)

    def series(self) -> pd.Series:
        cells, seen = self._cells, self._seen
        if seen & _WRAPPED:
            if seen & ~_WRAPPED == _F32:
                return pd.Series(np.asarray(cells, dtype=np.float32), copy=False)
            cells = [strip_text(c) for c in cells]
            seen &= ~_WRAPPED
            if seen & _F32:
                seen = (seen & ~_F32) | _FLOAT
        if seen == _INT:
            return _integer_series(cells, None, None)
        if seen == _STR:
            return pd.Series(np.array(cells, dtype=object), copy=False)
        if seen == _FLOAT:
            return pd.Series(np.asarray(cells, dtype=np.float64), copy=False)
        return frame_values(cells)


def generated_column(cells: list[Any]) -> list[Any] | pa.Array:
    """The generated cells of one derived column, ready for an Arrow table.

    Integers become an exact `int64` array, or `uint64` past int64 (a nullable one when a cell is
    missing), so the Arrow table never infers a type from them. Every other shape comes back
    unchanged and keeps Arrow's own inference.

    Raises:
        NotRepresentableError: the integers fit neither `int64` nor `uint64` together, or an
            integer beside a float is not exact as a float. Fixed text, no value.
    """
    kind = infer_dtype(cells, skipna=True)
    if kind == "mixed-integer-float" and inexact_object_cells(cells):
        raise NotRepresentableError(SafeText.const("integers and floats do not share one type"))
    if kind != "integer":
        return cells
    arr = object_cells(cells)
    mask = missing_mask(arr)
    kept = arr[~mask]
    domain = int_domain(int(min(kept)), int(max(kept)))
    arrow_type = pa.uint64() if domain == "uint64" else pa.int64()
    return pa.array([None if m else int(v) for v, m in zip(arr, mask, strict=True)], arrow_type)


def keep_width(series: pd.Series, dtype: Any) -> pd.Series:
    """`series` (integers built from Python ints) narrowed to the integer `dtype` of its source column.

    The width comes from the column's declared type, never from a scalar's type. A null-free
    result is the NumPy dtype, a result with missing cells the nullable array. A nonempty
    all-missing series becomes a nullable array of that width. Any other series that is not
    integer, or holds a value outside `dtype`, comes back unchanged."""
    target = np.dtype(dtype)
    if target.kind not in "iu":
        return series
    if len(series) and series.isna().all() and not pd.api.types.is_integer_dtype(series.dtype):
        # Only missing cells carry no type of their own; the source column still has one.
        empty = pd.arrays.IntegerArray(
            np.zeros(len(series), dtype=target), np.ones(len(series), bool)
        )
        return pd.Series(empty, index=series.index, name=series.name)
    if not pd.api.types.is_integer_dtype(series.dtype):
        return series
    mask = series.isna().to_numpy()
    kept = series[~mask]
    info = np.iinfo(target)
    if len(kept) and (int(kept.min()) < info.min or int(kept.max()) > info.max):
        return series
    data = series.fillna(0).to_numpy(dtype=target)
    built = pd.arrays.IntegerArray(data, mask) if mask.any() else data
    return pd.Series(built, index=series.index, name=series.name)


def produced_array(
    values: CellColumn | pd.Series | np.ndarray, *, width: Any = None
) -> np.ndarray | pd.api.extensions.ExtensionArray:
    """The checked entry point for a producer: the array to assign to a frame column.

    Takes a `CellColumn` (cells classified as the producer's loop made them) or an already typed
    buffer. A raw list or an object buffer is refused, because only the collector knows how to
    keep every integer exact; a producer that builds one hands the cells to a `CellColumn`.
    `width` is the integer dtype of a source column the result copies.
    """
    if isinstance(values, CellColumn):
        series = values.series()
    elif isinstance(values, (pd.Series, np.ndarray)) and not _is_cells(values):
        series = frame_values(values)
    else:
        raise TypeError("a producer hands over a CellColumn or a typed buffer, not raw cells")
    if width is not None:
        series = keep_width(series, width)
    return column_array(series)


def column_array(series: pd.Series) -> np.ndarray | pd.api.extensions.ExtensionArray:
    """The array to assign positionally to a frame column: the NumPy buffer itself for a NumPy
    dtype, the extension array otherwise (`to_numpy` on `Int64` would turn it into objects)."""
    if isinstance(series.dtype, np.dtype):
        return series.to_numpy()
    return series.array


def set_aside_cells(
    values: pd.Series, positions: Collection[int]
) -> tuple[pd.Series, dict[int, pa.Array]]:
    """`values` with the cells at `positions` set to missing, and each of those cells exact.

    A failed cell that cannot share a column with its neighbours (an integer beside text) is kept
    as a one-cell Arrow array, at the integer's own signed or unsigned 64-bit domain, so nothing
    rounds it. The other cells are rebuilt through `frame_values`, keeping the index and name; the
    input is not changed. A position outside the series is skipped, as is a missing cell.

    Raises:
        NotRepresentableError: a set-aside cell has no exact Arrow form (an integer beyond
            uint64). Fixed text, no value, no chained cause.
    """
    cells = np.array(values.to_numpy(dtype=object, na_value=None), dtype=object)
    cells[missing_mask(cells)] = None
    taken: dict[int, pa.Array] = {}
    for position in sorted({p for p in positions if 0 <= p < len(cells)}):
        if cells[position] is not None:
            taken[position] = _one_cell(cells[position])
            cells[position] = None
    survivors = frame_values(pd.Series(cells, index=values.index, name=values.name, dtype=object))
    return survivors, taken


def _one_cell(value: Any) -> pa.Array:
    kind = None
    if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)):
        value = int(value)
        kind = pa.uint64() if int_domain(value, value) == "uint64" else pa.int64()
    try:
        return pa.array([value], kind)
    except (pa.ArrowException, ValueError, TypeError, OverflowError) as exc:
        caught = exc  # classified and raised below, outside the handler: no chained cell text
    from decoy_engine.internal.pandas_compat import (
        raise_if_resource,
    )  # late: it imports this package

    raise_if_resource(caught)  # an allocation failure stays a memory failure, value-free
    raise NotRepresentableError(SafeText.const("a failed cell has no exact Arrow form")) from None
