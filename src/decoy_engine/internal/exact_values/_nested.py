"""Nested integer cells read without a float round trip (NESTED-SOURCE-EXACT).

`to_pandas` turns a `list<int64>` child array that holds a null into a `float64` ndarray for every
cell, which rounds each integer above 2**53. `exact_nested_cells` rebuilds such a column cell by
cell: a cell with no null leaf is the integer ndarray pyarrow gives for null-free input, and a cell
with a null leaf is an `object` ndarray of Python ints and None. Everything pyarrow already reads
exactly (other leaf types, struct fields that hold no nested integer) comes from pyarrow itself.
`arrow_widening.exact_nested_int_targets` names the columns that need this.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.internal.arrow_widening import list_values, needs_exact_nested


def _default_cells(array: pa.Array) -> np.ndarray[Any, np.dtype[np.object_]]:
    """pyarrow's own cells, as a writable object array."""
    return np.array(array.to_pandas(), dtype=object)


def _integer_cells(
    leaf: pa.Array, offsets: np.ndarray[Any, np.dtype[np.int64]], valid: np.ndarray[Any, Any]
) -> np.ndarray[Any, np.dtype[np.object_]]:
    """One ndarray per list: integer dtype when the list has no null leaf, else `object`."""
    cells = np.empty(len(offsets) - 1, dtype=object)
    if leaf.null_count == 0:
        dense = leaf.to_numpy(zero_copy_only=False).copy()
        for i in np.flatnonzero(valid):
            cells[i] = dense[offsets[i] : offsets[i + 1]]
        return cells
    dense = leaf.fill_null(0).to_numpy(zero_copy_only=False).copy()
    # nulls_before[k] is the count of null leaves in leaf[:k], so a list's own count is a difference.
    nulls_before = np.concatenate(([0], np.cumsum(~np.asarray(leaf.is_valid()))))
    for i in np.flatnonzero(valid):
        start, stop = int(offsets[i]), int(offsets[i + 1])
        if nulls_before[stop] == nulls_before[start]:
            cells[i] = dense[start:stop]
            continue
        cell = np.empty(stop - start, dtype=object)
        cell[:] = leaf.slice(start, stop - start).to_pylist()
        cells[i] = cell
    return cells


def _list_cells(array: pa.Array) -> np.ndarray[Any, np.dtype[np.object_]]:
    values, offsets = list_values(array)
    valid = np.asarray(array.is_valid())
    if pa.types.is_integer(values.type):
        return _integer_cells(values, offsets, valid)
    inner = _cells(values, in_list=True)
    cells = np.empty(len(array), dtype=object)
    for i in np.flatnonzero(valid):
        cells[i] = inner[offsets[i] : offsets[i + 1]]
    return cells


def _map_cells(array: pa.Array) -> np.ndarray[Any, np.dtype[np.object_]]:
    cells = _default_cells(array)
    items, offsets = list_values(array)
    inner = _cells(items, in_list=True)
    for i in np.flatnonzero(np.asarray(array.is_valid())):
        start = int(offsets[i])
        cells[i] = [(k, inner[start + j]) for j, (k, _) in enumerate(cells[i])]
    return cells


def _struct_cells(array: pa.StructArray, *, in_list: bool) -> np.ndarray[Any, np.dtype[np.object_]]:
    cells = _default_cells(array)
    valid = np.asarray(array.is_valid())
    for field, child in zip(array.type, array.flatten(), strict=True):
        if not needs_exact_nested(child, in_list=in_list):
            continue
        inner = _cells(child, in_list=in_list)
        for i in np.flatnonzero(valid):
            cells[i][field.name] = inner[i]
    return cells


def _cells(array: pa.Array, *, in_list: bool = False) -> np.ndarray[Any, np.dtype[np.object_]]:
    """`in_list` is True below a list, where pyarrow reads a null integer as a float."""
    if not needs_exact_nested(array, in_list=in_list):
        return _default_cells(array)
    if pa.types.is_integer(array.type):
        # A struct's integer field under a list: a Python int or None per row.
        cells = np.empty(len(array), dtype=object)
        cells[:] = array.to_pylist()
        return cells
    if pa.types.is_map(array.type):
        return _map_cells(array)
    if pa.types.is_struct(array.type):
        return _struct_cells(array, in_list=in_list)
    return _list_cells(array)


def exact_nested_cells(
    column: pa.Array | pa.ChunkedArray,
) -> np.ndarray[Any, np.dtype[np.object_]]:
    """The cells of a nested column whose integer leaves keep every value, one per row."""
    array = column.combine_chunks() if isinstance(column, pa.ChunkedArray) else column
    if isinstance(array, pa.ChunkedArray):  # zero chunks
        array = pa.array([], type=column.type)
    return _cells(array)
