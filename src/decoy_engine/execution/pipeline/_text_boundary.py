"""The one place the unified slice changes a source table's text width.

Polars, DuckDB and some Parquet writers produce `large_string`. The slice's kernels, its
round-trip check and its resident-type gate all work on `string`, so a column a string-domain
rule targets is narrowed once, before the pandas frame is built. The cast itself stays in
`_arrow_types.narrow_text`, the owner of offset width (LARGE-STRING-CAST S3a).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

import pyarrow as pa

from decoy_engine._arrow_types import narrow_text
from decoy_engine.execution._operator_registry import OPERATORS

# Passthrough has a string domain too, but it never changes a value, so its column is written
# from the source as stored. group_key has no target-type gate (its domain is None).
_NOT_NARROWED = frozenset({"passthrough", "group_key"})


def targeted_text_columns(config: Mapping[str, Any], table: str) -> frozenset[str]:
    """The columns of `table` whose strategy takes `string` in the unified slice."""
    entries: list[Any] = []
    for table_cfg in config.get("tables") or ():
        if isinstance(table_cfg, Mapping) and table_cfg.get("name") == table:
            entries = list(table_cfg.get("columns") or ())
            break
    names: set[str] = set()
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        spec = OPERATORS.get(entry.get("strategy"))  # type: ignore[arg-type]
        name = entry.get("name")
        if (
            spec is not None
            and isinstance(name, str)
            and spec.strategy not in _NOT_NARROWED
            and spec.unified_resident_types is not None
            and pa.string() in spec.unified_resident_types
        ):
            names.add(name)
    return frozenset(names)


def narrow_targeted_text(table: pa.Table, targeted: Collection[str]) -> pa.Table:
    """`table` with every targeted `large_string` column as `string`, as a new table.

    Returns the input object when nothing needs narrowing. When one array holds more text than
    32-bit offsets address, it returns the input unchanged, so the existing round-trip check
    declines the table to the oracle. The handler returns after it closes, so no cause or
    context travels."""
    names = [
        name
        for name in table.column_names
        if name in targeted and pa.types.is_large_string(table.schema.field(name).type)
    ]
    if not names:
        return table
    narrowed = table
    failed = False
    try:
        for name in names:
            position = narrowed.schema.get_field_index(name)
            chunks = [narrow_text(chunk) for chunk in narrowed.column(position).chunks]
            narrowed = narrowed.set_column(
                position, name, pa.chunked_array(chunks, type=pa.string())
            )
    except pa.ArrowInvalid:
        failed = True
    return table if failed else narrowed
