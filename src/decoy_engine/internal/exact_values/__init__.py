"""Exact integer values for produced columns (EXACT-PRODUCED-INTS).

Public surface: `CellColumn` collects cells a row loop produces and classifies them as they arrive, `produced_array` is the checked entry a producer assigns from, `column_array` is the positional assignment form of a column, `frame_values` builds one frame column from original cells without a float
round trip, `exact_int_array` builds a nullable integer array from ints and None, and
`inexact_object_cells` says whether an object column holds numbers no single Arrow type keeps.
"""

from __future__ import annotations

from decoy_engine.internal.exact_values._frame import (
    CellColumn,
    column_array,
    frame_values,
    keep_width,
    produced_array,
)
from decoy_engine.internal.exact_values._ints import (
    IntRangeError,
    NotRepresentableError,
    exact_int_array,
    inexact_object_cells,
)

__all__ = [
    "CellColumn",
    "IntRangeError",
    "NotRepresentableError",
    "column_array",
    "exact_int_array",
    "frame_values",
    "inexact_object_cells",
    "keep_width",
    "produced_array",
]
