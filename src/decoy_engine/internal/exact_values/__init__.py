"""Exact integer values for produced columns (EXACT-PRODUCED-INTS).

The numeric model for derived values is in `_scalars`: `evaluator_scalar` (the one scalar entry),
`parse_bound` and `clip_exact` (bounds), `float_edge` (the rounding-direction helper).

Public surface: `CellColumn` collects cells a row loop produces and classifies them as they arrive, `produced_array` is the checked entry a producer assigns from, `column_array` is the positional assignment form of a column, `frame_values` builds one frame column from original cells without a float
round trip, `exact_int_array` builds a nullable integer array from ints and None,
`inexact_object_cells` says whether an object column holds numbers no single Arrow type keeps, and
`exact_nested_cells` reads a nested integer column that holds a null leaf without a float round trip,
`labels_keep_integers` checks mapped categorical labels against the integers that made them, and `pool_picks` turns the values a pool sampler picked into one exact column array.
`table_to_pandas_exact` is the public exact read of an Arrow table (EXACT-READ).
`keeps_proven_type` says whether a proven nested type survives a read, and `typed_cells` builds the
frame's cells at that proven type, checked, with no inference (EXACT-PRODUCED-INTS E3).
"""

from __future__ import annotations

from decoy_engine.internal.exact_values._frame import (
    CellColumn,
    column_array,
    frame_values,
    generated_column,
    keep_width,
    produced_array,
)
from decoy_engine.internal.exact_values._ints import (
    IntRangeError,
    NotRepresentableError,
    exact_int_array,
    inexact_object_cells,
    is_integer_cell,
    labels_keep_integers,
)
from decoy_engine.internal.exact_values._nested import exact_nested_cells
from decoy_engine.internal.exact_values._pool import pool_picks
from decoy_engine.internal.exact_values._read import table_to_pandas_exact
from decoy_engine.internal.exact_values._scalars import (
    BoundSyntaxError,
    Float32Text,
    Float64Text,
    bounds_inverted,
    clip_exact,
    contains,
    divide,
    evaluator_scalar,
    exact_bound,
    float_edge,
    parse_bound,
    result_text,
    strip_text,
)
from decoy_engine.internal.exact_values._typed import keeps_proven_type, typed_cells

__all__ = [
    "BoundSyntaxError",
    "CellColumn",
    "Float32Text",
    "Float64Text",
    "IntRangeError",
    "NotRepresentableError",
    "bounds_inverted",
    "clip_exact",
    "column_array",
    "contains",
    "divide",
    "evaluator_scalar",
    "exact_bound",
    "exact_int_array",
    "exact_nested_cells",
    "float_edge",
    "frame_values",
    "generated_column",
    "inexact_object_cells",
    "is_integer_cell",
    "keep_width",
    "keeps_proven_type",
    "labels_keep_integers",
    "parse_bound",
    "pool_picks",
    "produced_array",
    "result_text",
    "strip_text",
    "table_to_pandas_exact",
    "typed_cells",
]
