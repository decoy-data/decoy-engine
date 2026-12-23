"""The public exact read of an Arrow table: stored index removed, integers kept exact.

`table_to_pandas_exact` converts through main's footer-aware path (`arrow_to_frame`, inside
`table_to_pandas_exact_ints`) and changes two things: the stored pandas index is dropped before
conversion, and an integer column with nulls that pandas would round through float64 is read as
its own nullable integer type. This module holds no `to_pandas` call and names no pandas dtype.
`pandas_compat` imports `exact_values`, so its helpers are imported inside the function.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NoReturn

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import source_column_fallback
from decoy_engine._pandas_meta import MalformedMeta, effective_meta, parse_source_meta
from decoy_engine.safe_output import read_projection

if TYPE_CHECKING:
    from collections.abc import Callable


def _checked_blob(
    schema: pa.Schema, refuse: Callable[[str | None], NoReturn]
) -> tuple[pa.Schema, dict[str, Any]]:
    """The projected schema and kept footer of `schema`, or a coded refusal when it cannot be
    checked. The footer comes from `effective_meta`: an undecodable or unusable footer both come
    back with no blob, so the caller's `refuse` policy applies to each, and a footer conversion
    would drop is refused here."""
    meta = effective_meta(schema)
    if meta.blob is None or isinstance(parse_source_meta(meta.schema), MalformedMeta):
        refuse(None)
    return meta.schema, meta.blob


def _data_table(
    table: pa.Table, refuse: Callable[[str | None], NoReturn]
) -> tuple[pa.Table, list[str]]:
    """`table` without its stored index fields and descriptors, and the display label of each
    kept field. Anything the footer does not state exactly is refused, never guessed."""
    names = table.schema.names
    if len(set(names)) != len(names):
        refuse(None)
    if b"pandas" not in (table.schema.metadata or {}):
        return table, list(names)
    # The shape of every descriptor is judged before any early return, so a table with only an
    # index field, or with no field, is held to the same rule as one with data.
    schema, blob = _checked_blob(table.schema, refuse)
    columns = blob["columns"]
    bound = [c.get("field_name") for c in columns]
    if not names:  # every descriptor was projected away; the row count is the whole table
        if not all(isinstance(b, str) for b in bound):
            refuse(None)
        return table, []
    if any(not isinstance(b, str) or b not in names for b in bound):
        refuse(None)
    owned = {i for i in blob["index_columns"] if isinstance(i, str)}
    kept = [n for n in names if n not in owned]
    if not kept:
        return table, []
    labels = _labels(schema, kept, refuse)
    if len(set(labels)) != len(labels):
        refuse(None)
    # The footer of the kept fields comes from the carrier's one read entry, from the descriptors
    # judged above; it never re-parses them.
    result = table.select(kept).cast(read_projection(table.schema, blob, kept, refuse))
    return result, labels


def _reads_exact_integer(dtype: Any) -> bool:
    """True for a pandas integer extension dtype (`Int64`, `int64[pyarrow]`), which holds nulls."""
    return not isinstance(dtype, np.dtype) and pd.api.types.is_integer_dtype(dtype)


def _labels(
    schema: pa.Schema, kept: list[str], refuse: Callable[[str | None], NoReturn]
) -> list[str]:
    """The display label of each kept field: the stored `name` when it is text, else the field
    name. A field with no descriptor keeps its field name. One owner reads the descriptors."""
    meta = parse_source_meta(schema)
    if isinstance(meta, MalformedMeta):
        refuse(None)
    try:
        stored = meta.labels()
    except TypeError:
        refuse(None)
    return [stored[n] if isinstance(stored.get(n), str) else n for n in kept]


@reasons.refusal_boundary(source_column_fallback, entry="table_to_pandas_exact")
def table_to_pandas_exact(
    table: pa.Table, *, on_unrepresentable: Callable[[str | None], NoReturn] | None = None
) -> pd.DataFrame:
    """Experimental: the data columns of `table` as pandas, each integer kept exact.

    The stored pandas index is dropped and the frame has a fresh unnamed `RangeIndex`. Columns
    carry their stored display labels (the physical field name when a label is not text), and
    dtypes are the ones the pandas footer describes, except that an integer column with nulls
    that `to_pandas()` would round through float64 is a matching-width pandas nullable integer.
    A footer that cannot be checked, repeated field names or repeated labels are refused with a
    coded, value-free error. `on_unrepresentable(column)` must raise.
    """
    from decoy_engine._execution_error import source_column_unrepresentable
    from decoy_engine.internal.pandas_compat import (
        arrow_to_frame,
        table_to_pandas_exact_ints,
    )

    refuse = on_unrepresentable or source_column_unrepresentable()
    num_rows = table.num_rows
    result, labels = _data_table(table, refuse)
    if not labels:
        return pd.DataFrame(index=pd.RangeIndex(num_rows))
    nulled = [
        f.name for f in result.schema if pa.types.is_integer(f.type) and result[f.name].null_count
    ]
    targets: list[str] = []
    if nulled:
        probe = arrow_to_frame(result.slice(0, 0), on_unrepresentable=refuse)
        # The integers main would round: a null-bearing integer the probe reads as a NumPy
        # dtype, or one a stale descriptor points at a non-integer dtype (a `string` footer
        # over a physical int64 converts through float). Only a footer integer extension dtype
        # keeps main's read.
        targets = [n for n in nulled if not _reads_exact_integer(probe[n].dtype)]
    frame = table_to_pandas_exact_ints(result, targets, on_unrepresentable=refuse)
    if len(frame.columns) != len(labels) or len(frame) != num_rows:
        refuse(None)
    frame.columns = pd.Index(labels, dtype=object)
    frame.index = pd.RangeIndex(num_rows)
    return frame
