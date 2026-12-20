"""Frame cells of a proven nested integer column, checked and built at the proven type.

A gated write proves a complete nested integer column (E3, N8), and a later read keeps its Arrow
type while the final frame supplies every value. The frame holds the cells as Python ints, lists,
tuples, one-dimensional ndarrays and dicts, with `None` or `pd.NA` for a missing child. This leaf
reads those cells in physical row order, checks each one against the proven type, and builds the
array with Arrow's typed construction (`pa.array(cells, type=...)`). Arrow never infers a type, no
cell passes through a float and pandas does no alignment, which is the E1 and E2 exact-cell
convention: the original Python ints are the only source of a value.

`keeps_proven_type` is the one eligibility rule. The store asks it to decide which proof survives a
read, and `typed_cells` asks it before building, so the two cannot drift. A type is eligible when
it is a plain list (list, large list, fixed-size list) or a struct with at least one field, built
only from these containers, with an integer at every leaf. A scalar root, a map, a list view, a
dictionary, an extension and any non-integer leaf are not eligible and keep their earlier path.

Every refusal is `NotRepresentableError` with fixed text. A cell, a key or a width never reaches a
message, and a failure raised by Arrow is translated after its handler has closed, so the error
carries no cause and no context.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine._arrow_types import type_kind, type_nodes
from decoy_engine._safe_text import SafeText
from decoy_engine.internal.arrow_widening import PLAIN_LIST_KINDS
from decoy_engine.internal.exact_values._ints import NotRepresentableError, missing_mask

_BUILD_FAILURES: Final = (pa.ArrowException, TypeError, ValueError, OverflowError)


# One literal text per reason, so no text is built at run time (F31 literal-only rule).
_REFUSALS: Final = {
    "kind": SafeText.const("cells do not fit the proven integer type (kind)"),
    "range": SafeText.const("cells do not fit the proven integer type (range)"),
    "null": SafeText.const("cells do not fit the proven integer type (null)"),
    "shape": SafeText.const("cells do not fit the proven integer type (shape)"),
    "field": SafeText.const("cells do not fit the proven integer type (field)"),
    "length": SafeText.const("cells do not fit the proven integer type (length)"),
    "type": SafeText.const("cells do not fit the proven integer type (type)"),
    "build": SafeText.const("cells do not fit the proven integer type (build)"),
}


def _refusal(what: str) -> NotRepresentableError:
    return NotRepresentableError(_REFUSALS[what])


def keeps_proven_type(arrow_type: pa.DataType) -> bool:
    """Whether a column of `arrow_type` keeps its proven type through a read.

    True for a nested root built only from plain lists and non-empty structs, with an integer at
    every leaf. False for a scalar root and for anything else (map, view, dictionary, extension,
    empty struct, a non-integer leaf)."""
    if pa.types.is_integer(arrow_type) or type_kind(arrow_type) not in {
        *PLAIN_LIST_KINDS,
        "struct",
    }:
        return False
    for node in type_nodes(arrow_type):
        kind = type_kind(node)
        if kind == "struct":
            if node.num_fields == 0:
                return False
        elif kind not in PLAIN_LIST_KINDS and not pa.types.is_integer(node):
            return False
    return True


def _bounds(arrow_type: pa.DataType) -> tuple[int, int]:
    info = np.iinfo(arrow_type.to_pandas_dtype())
    return int(info.min), int(info.max)


def _is_missing(value: object) -> bool:
    return value is None or value is pd.NA


def _integer(value: object, arrow_type: pa.DataType) -> int:
    """`value` as a Python int inside the declared width. Bool, timedelta and floats are not ints."""
    if not isinstance(value, (int, np.integer)) or isinstance(value, (bool, np.timedelta64)):
        raise _refusal("kind")
    low, high = _bounds(arrow_type)
    exact = int(value)
    if not low <= exact <= high:
        raise _refusal("range")
    return exact


def _child(value: object, field: pa.Field) -> Any:
    if _is_missing(value):
        if not field.nullable:
            raise _refusal("null")
        return None
    return _cell(value, field.type)


def _items(value: object, arrow_type: pa.DataType) -> list[Any]:
    """The elements of a list cell: a list, a tuple or a one-dimensional ndarray."""
    leaf = arrow_type.value_type
    if isinstance(value, np.ndarray):
        if value.ndim != 1:
            raise _refusal("shape")
        if value.size == 0:
            return []
        if value.dtype.kind in "iu" and pa.types.is_integer(leaf):
            low, high = _bounds(leaf)
            if int(value.min()) < low or int(value.max()) > high:
                raise _refusal("range")
            return value.tolist()
        return list(value)
    if isinstance(value, (list, tuple)):
        return list(value)
    raise _refusal("shape")


def _cell(value: object, arrow_type: pa.DataType) -> Any:
    kind = type_kind(arrow_type)
    if kind == "struct":
        if not isinstance(value, dict):
            raise _refusal("shape")
        fields = {
            arrow_type.field(i).name: arrow_type.field(i) for i in range(arrow_type.num_fields)
        }
        if not value.keys() <= fields.keys():
            raise _refusal("field")
        return {name: _child(value.get(name), field) for name, field in fields.items()}
    if kind in PLAIN_LIST_KINDS:
        items = _items(value, arrow_type)
        if kind == "fixed_size_list" and len(items) != arrow_type.list_size:
            raise _refusal("length")
        return [_child(item, arrow_type.value_field) for item in items]
    return _integer(value, arrow_type)


def _rows(cells: Sequence[object] | np.ndarray) -> np.ndarray:
    """A one-dimensional object array holding one cell per row, whatever the input."""
    if isinstance(cells, np.ndarray):
        if cells.ndim != 1:
            raise _refusal("shape")
        return cells if cells.dtype == object else cells.astype(object)
    rows = np.empty(len(cells), dtype=object)
    for position, cell in enumerate(cells):
        rows[position] = cell
    return rows


def typed_cells(
    cells: Sequence[object] | np.ndarray, arrow_type: pa.DataType, *, nullable: bool = True
) -> pa.Array:
    """One Arrow array of `arrow_type` from the frame's row `cells`, every cell checked first.

    A row that is None, NaN or `pd.NA` is a null row. Below the row only None and `pd.NA` are
    missing: a NaN child is a float and is refused. Raises `NotRepresentableError` with fixed text
    for an ineligible type, a cell of the wrong shape or kind, an integer outside its width, a
    wrong fixed length, a struct key the type does not name or a null where none is allowed."""
    if not keeps_proven_type(arrow_type):
        raise _refusal("type")
    rows = _rows(cells)
    missing = missing_mask(rows)
    if not nullable and missing.any():
        raise _refusal("null")
    built = [
        None if gone else _cell(row, arrow_type) for row, gone in zip(rows, missing, strict=True)
    ]
    try:
        return pa.array(built, type=arrow_type)
    except _BUILD_FAILURES as exc:
        caught = exc
    from decoy_engine.internal.pandas_compat import (  # late: pandas_compat imports this package
        raise_if_resource,
    )

    raise_if_resource(caught)
    raise _refusal("build")
