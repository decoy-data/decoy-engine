"""Nested integer cells read without a float round trip (NESTED-SOURCE-EXACT).

`to_pandas` turns a `list<int64>` child array that holds a null into a `float64` ndarray for every
cell, which rounds each integer above 2**53. `exact_nested_cells` rebuilds such a column cell by
cell: a cell with no null leaf is the integer ndarray pyarrow gives for null-free input, and a cell
with a null leaf is an `object` ndarray of Python ints and None. Everything pyarrow already reads
exactly (other leaf types, struct fields that hold no nested integer) comes from pyarrow itself,
through the converter the caller passes in, so this leaf has no pandas read of its own.
`arrow_widening.exact_nested_int_targets` names the columns that need this.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, NoReturn, Protocol

import numpy as np
import pyarrow as pa

from decoy_engine._arrow_types import type_kind
from decoy_engine.internal.arrow_widening import list_values, needs_exact_nested

_Cells = np.ndarray[Any, np.dtype[np.object_]]


class _Read(Protocol):
    """The caller's Arrow-to-pandas converter, as `pandas_compat.arrow_to_series` has it."""

    def __call__(
        self,
        array: pa.Array | pa.ChunkedArray,
        *,
        on_unrepresentable: Callable[[str], NoReturn],
        name: str = "",
    ) -> Any: ...


def _integer_cells(
    leaf: pa.Array, offsets: np.ndarray[Any, Any], valid: np.ndarray[Any, Any]
) -> _Cells:
    """One ndarray per list: integer dtype when the list has no null leaf, else `object`."""
    cells = np.empty(len(offsets) - 1, dtype=object)
    dense = leaf.fill_null(0).to_numpy(zero_copy_only=False).copy()
    # nulls_before[k] counts the null leaves in leaf[:k], so a list's own count is a difference.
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


class _Rebuild:
    """Rebuilds the nodes that need it; every other node is `read` by pyarrow itself."""

    def __init__(
        self,
        read: _Read,
        on_unrepresentable: Callable[[str], NoReturn],
        name: str,
    ) -> None:
        self._read = read
        self._refuse = on_unrepresentable
        self._name = name

    def _default(self, array: pa.Array) -> _Cells:
        return np.array(
            self._read(array, on_unrepresentable=self._refuse, name=self._name), dtype=object
        )

    def cells(self, array: pa.Array, *, in_list: bool = False) -> _Cells:
        """`in_list` is True below a list or a struct, where pyarrow reads a null integer through a float."""
        if not needs_exact_nested(array, in_list=in_list):
            return self._default(array)
        if pa.types.is_integer(array.type):
            # A struct's integer field under a list: a Python int or None per row.
            cells = np.empty(len(array), dtype=object)
            cells[:] = array.to_pylist()
            return cells
        if type_kind(array.type) == "map":
            return self._map(array)
        if type_kind(array.type) == "struct":
            return self._struct(array, in_list=in_list)
        return self._list(array)

    def _list(self, array: pa.Array) -> _Cells:
        values, offsets = list_values(array)
        valid = np.asarray(array.is_valid())
        if pa.types.is_integer(values.type):
            return _integer_cells(values, offsets, valid)
        inner = self.cells(values, in_list=True)
        cells = np.empty(len(array), dtype=object)
        for i in np.flatnonzero(valid):
            cells[i] = inner[offsets[i] : offsets[i + 1]]
        return cells

    def _map(self, array: pa.Array) -> _Cells:
        cells = self._default(array)
        items, offsets = list_values(array)
        inner = self.cells(items, in_list=True)
        for i in np.flatnonzero(np.asarray(array.is_valid())):
            start = int(offsets[i])
            cells[i] = [(k, inner[start + j]) for j, (k, _) in enumerate(cells[i])]
        return cells

    def _struct(self, array: pa.StructArray, *, in_list: bool) -> _Cells:
        cells = self._default(array)
        valid = np.asarray(array.is_valid())
        for field, child in zip(array.type, array.flatten(), strict=True):
            if not needs_exact_nested(child, in_list=True):
                continue
            inner = self.cells(child, in_list=True)
            for i in np.flatnonzero(valid):
                cells[i][field.name] = inner[i]
        return cells


def exact_nested_cells(
    column: pa.Array | pa.ChunkedArray,
    read: _Read,
    on_unrepresentable: Callable[[str], NoReturn],
    name: str,
) -> _Cells:
    """The cells of a nested column whose integer leaves keep every value, one per row.

    `read(array, on_unrepresentable=..., name=...)` is the caller's one Arrow-to-pandas converter,
    used for every part pyarrow already reads exactly. `name` is the column's own name, which the
    refusal callback is told, as `table_to_pandas_exact_ints` tells it for an exact-int column."""
    array = column.combine_chunks() if isinstance(column, pa.ChunkedArray) else column
    if isinstance(array, pa.ChunkedArray):  # a column with no chunk
        array = pa.array([], type=column.type)
    return _Rebuild(read, on_unrepresentable, name).cells(array)
