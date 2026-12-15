"""Support for the unconfigured passthrough type test: which nested types a Parquet source can hold
and `pa.array(..., type=...)` rebuilds exactly from pandas cells."""

from __future__ import annotations

import functools

import pyarrow as pa

from decoy_engine._arrow_types import type_kind

_REBUILT_KINDS = frozenset({"list", "large_list", "fixed_size_list", "struct", "map"})
_LIST_VIEW_KINDS = frozenset({"list_view", "large_list_view"})


@functools.cache
def parquet_stores_list_views() -> bool:
    """Whether this pyarrow's Parquet writer accepts both list view types.

    Asked of the writer, never read from a version number: pyarrow 24 raises
    `ArrowNotImplementedError`, pyarrow 26 stores them, so a source file holds one only there."""
    import pyarrow.parquet as pq

    for make in (getattr(pa, "list_view", None), getattr(pa, "large_list_view", None)):
        if make is None:
            return False
        try:
            pq.write_table(pa.table({"x": pa.array([], make(pa.int64()))}), pa.BufferOutputStream())
        except pa.ArrowNotImplementedError:
            return False
    return True


def rebuilds_with_source_type(arrow_type: pa.DataType) -> bool:
    """A list view counts only where the Parquet writer stores one; unions are left out: Parquet
    cannot store them."""
    kind = type_kind(arrow_type)
    return kind in _REBUILT_KINDS or (kind in _LIST_VIEW_KINDS and parquet_stores_list_views())
