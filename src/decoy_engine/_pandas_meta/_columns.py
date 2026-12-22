"""Column facts read from the `b"pandas"` footer blob of an Arrow schema.

Three readers answer three questions about one schema: which fields the blob marks as stored
index columns, which names remain once those are dropped, and which fields it marks as pandas
nullable dtypes. Profile and execution both import them from here, so neither reaches into the
other's package for a schema fact. Imports only `pyarrow`.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from decoy_engine._pandas_meta._source_meta import decode_pandas_blob

_PANDAS_NULLABLE_DTYPES = frozenset(
    (
        *(f"Int{w}" for w in (8, 16, 32, 64)),
        *(f"UInt{w}" for w in (8, 16, 32, 64)),
        *(f"Float{w}" for w in (32, 64)),
        "boolean",
        "string",
    )
)


def is_column_entry(entry: object) -> bool:
    """A `columns` member carrying the two type keys pyarrow reads from every entry."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("pandas_type"), str)
        and isinstance(entry.get("numpy_type"), str)
    )


def index_entries(schema: pa.Schema) -> list[Any]:
    """The `index_columns` list of a footer the Arrow-to-pandas conversion keeps, else empty.

    A blob without a usable `columns` or `index_columns` list is dropped there, so its entries
    describe nothing. This is the one reading of the footer's index, so every selector agrees with
    the converter."""
    blob = decode_pandas_blob(schema)
    if not isinstance(blob, dict):
        return []
    columns, index = blob.get("columns"), blob.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return []
    return list(index) if all(is_column_entry(c) for c in columns) else []


def stored_index_names(schema: pa.Schema) -> list[str]:
    """The stored index fields the footer names, in footer order, each once.

    A name the schema does not hold (stale metadata) is not one."""
    held = set(schema.names)
    entries = dict.fromkeys(x for x in index_entries(schema) if isinstance(x, str))
    return [c for c in entries if c in held]


def stored_index_fields(schema: pa.Schema) -> set[str]:
    """Physical fields the `pandas` metadata marks as index columns (see `stored_index_names`)."""
    return set(stored_index_names(schema))


def arrow_columns(schema: pa.Schema) -> tuple[str, ...]:
    """Column names of an Arrow schema, without a stored pandas index field."""
    index = stored_index_fields(schema)
    return tuple(n for n in schema.names if n not in index)


def pandas_nullable_columns(schema: pa.Schema) -> frozenset[str]:
    """Field names the schema's `b"pandas"` metadata marks as pandas nullable dtypes.

    A frame written from `Int8`, `boolean` and the like carries a validity mask even
    when no value is null, and pandas reads it back as the nullable extension dtype.
    Malformed metadata marks nothing.
    """
    try:
        blob: Any = decode_pandas_blob(schema)
        columns = blob["columns"]
        return frozenset(
            str(c.get("field_name") or c["name"])
            for c in columns
            if c.get("numpy_type") in _PANDAS_NULLABLE_DTYPES
        )
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return frozenset()
