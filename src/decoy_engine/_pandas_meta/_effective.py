"""The pandas footer as the Arrow-to-pandas conversion reads it: the one place the rule lives.

Conversion first drops the descriptors of fields the table no longer holds (`present_fields_meta`),
then keeps the footer only if what is left is usable (`columns` and `index_columns` lists, every
column entry carrying `pandas_type` and `numpy_type`). A footer that fails that test is dropped
and its index names stay data columns. Every reader that must agree with the conversion (index
discovery, the exact-read selector, output assembly, memory pricing) takes `effective_meta`, so the
projection, the validity decision and the stored index names are decided once. Imports only
`pyarrow` and this package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine._pandas_meta._source_meta import decode_pandas_blob, present_fields_meta


def _is_column_entry(entry: object) -> bool:
    """A `columns` member carrying the two type keys pyarrow reads from every entry."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("pandas_type"), str)
        and isinstance(entry.get("numpy_type"), str)
    )


@dataclass(frozen=True)
class EffectiveMeta:
    """`schema` with its projected footer, and the decoded footer when conversion keeps it.

    `blob` is None when the footer is absent, undecodable or unusable. `index_entries` are the
    raw `index_columns` members (a name or a range descriptor) of a kept footer."""

    schema: pa.Schema
    blob: dict[str, Any] | None
    index_entries: tuple[Any, ...]

    @property
    def columns(self) -> tuple[dict[str, Any], ...]:
        return tuple(self.blob["columns"]) if self.blob is not None else ()

    @property
    def index_names(self) -> tuple[str, ...]:
        """The stored index fields, in footer order, each once. A name the schema does not hold is
        not one."""
        if self.blob is None:
            # An undecodable footer fails here as it always has: pyarrow's own read raises a
            # decode error that names a position, never the text. A decodable but unusable
            # footer returns and yields no index names.
            self.schema.pandas_metadata  # noqa: B018
        held = set(self.schema.names)
        named = dict.fromkeys(x for x in self.index_entries if isinstance(x, str))
        return tuple(name for name in named if name in held)


def effective_meta(schema: pa.Schema) -> EffectiveMeta:
    """The footer of `schema` as conversion reads it (projection, then the validity decision)."""
    projected = present_fields_meta(schema)
    blob = decode_pandas_blob(projected)
    if not isinstance(blob, dict):
        return EffectiveMeta(projected, None, ())
    columns, index = blob.get("columns"), blob.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return EffectiveMeta(projected, None, ())
    if not all(_is_column_entry(c) for c in columns):
        return EffectiveMeta(projected, None, ())
    return EffectiveMeta(projected, blob, tuple(index))
