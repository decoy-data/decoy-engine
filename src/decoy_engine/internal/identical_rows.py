"""Which rows of two aligned columns hold the same value, one answer per row.

`identity_facts` counts. The no-own-value draw needs the row mask. Each bit equals what
`identity_facts` reports for that one pair alone, so a batch, a split or a neighbour never
changes a row's answer. A pair the authority refuses (`CellNotComparableError`,
`UnreadableCellError`) gets False and leaves every other row untouched.
"""

from __future__ import annotations

import importlib
from typing import Any, TypeAlias

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.internal.cell_atoms import CellNotComparableError, unboxed
from decoy_engine.internal.cell_identity import (
    _candidates,
    _form,
    cells_same,
    identity_facts,
    read_cells,
)
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.cell_typed import common_pair, typed_array, valid_mask
from decoy_engine.internal.pandas_compat import unwidened

__all__ = ["identical_rows", "row_of", "spellings"]

pc: Any = importlib.import_module("pyarrow.compute")
Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
_REFUSED = (CellNotComparableError, UnreadableCellError)


def row_of(column: Column, i: int) -> Column:
    """Row `i` of `column` as a column of one cell."""
    if isinstance(column, pd.Series):
        return column.iloc[i : i + 1]
    return column.slice(i, 1)


def spellings(x: object) -> frozenset[str]:
    """The texts a non-text cell is the same value as (its export spellings), for a lookup index.

    Raises `CellNotComparableError` for a cell the authority refuses."""
    return frozenset(_candidates(x, _form(unboxed(x), set())))


def _typed_rows(src: Column, out: Column) -> np.ndarray | None:
    """The row mask by Arrow kernels, or None when `identity_facts` would read cell by cell."""
    try:
        typed_a, typed_b = typed_array(unwidened(src)), typed_array(unwidened(out))
        common = None if typed_a is None or typed_b is None else common_pair(typed_a, typed_b)
        if common is None:
            return None
        a, b = common
        both = pc.and_(valid_mask(a), valid_mask(b))
        equal = pc.fill_null(pc.and_(pc.equal(a, b), both), False)
        return np.asarray(equal.to_numpy(zero_copy_only=False), dtype=bool)
    except (OverflowError, pa.ArrowException):
        return None


def _one_pair(src: Column, out: Column, i: int) -> bool:
    try:
        return identity_facts(row_of(src, i), row_of(out, i)).identical == 1
    except _REFUSED:
        return False


def _cell_rows(src: Column, out: Column) -> np.ndarray:
    mask = np.zeros(len(src), dtype=bool)
    unreadable = False
    try:
        pairs = list(zip(read_cells(src), read_cells(out), strict=True))
    except UnreadableCellError:
        unreadable = True
    if unreadable:
        # One bad cell must not decide the others: read each pair on its own.
        for i in range(len(src)):
            mask[i] = _one_pair(src, out, i)
        return mask
    for i, (x, y) in enumerate(pairs):
        try:
            mask[i] = cells_same(x, y)
        except _REFUSED:
            mask[i] = False
    return mask


def identical_rows(src: Column, out: Column) -> np.ndarray:
    """A boolean mask: True where the source cell and the output cell are the same value.

    Raises:
        ValueError: The columns differ in length."""
    if len(src) != len(out):
        raise ValueError("identical_rows: the columns differ in length")
    typed = _typed_rows(src, out)
    return typed if typed is not None else _cell_rows(src, out)
