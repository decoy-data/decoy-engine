"""Arrow-to-pandas descriptor foundation: the one table of what pyarrow writes into the
`b"pandas"` footer blob for each Arrow type.

Native admission reads `PLAIN_PAIRS` and `COLUMN_INDEX_ENTRY` to decide which source metadata it
can prove an identity conversion for. Profile and execution read the stored-index and nullable
column facts from `_columns`. The output sanitizer (`safe_output`) reads `pairs_for` and
`column_metadata` to rebuild the blob of an output file from the output schema alone. Each keeps
its own policy; this package holds only the facts. Imports only `pyarrow`.
"""

from __future__ import annotations

from decoy_engine._pandas_meta._attrs import WIDENED_ATTR, stored_attrs
from decoy_engine._pandas_meta._columns import (
    arrow_columns,
    pandas_nullable_columns,
    stored_index_fields,
)
from decoy_engine._pandas_meta._descriptors import (
    COLUMN_INDEX_ENTRY,
    PLAIN_PAIRS,
    column_metadata,
    pairs_for,
)
from decoy_engine._pandas_meta._effective import EffectiveMeta, checked_meta, effective_meta
from decoy_engine._pandas_meta._source_meta import (
    MalformedMeta,
    SourceMeta,
    decode_pandas_blob,
    parse_source_meta,
    present_fields_meta,
    source_meta_from,
    without_fields_meta,
)

__all__ = [
    "COLUMN_INDEX_ENTRY",
    "PLAIN_PAIRS",
    "WIDENED_ATTR",
    "EffectiveMeta",
    "MalformedMeta",
    "SourceMeta",
    "arrow_columns",
    "checked_meta",
    "column_metadata",
    "decode_pandas_blob",
    "effective_meta",
    "pairs_for",
    "pandas_nullable_columns",
    "parse_source_meta",
    "present_fields_meta",
    "source_meta_from",
    "stored_attrs",
    "stored_index_fields",
    "without_fields_meta",
]
