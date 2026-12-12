"""Test builders for the REMAP `RemapPairing` proof the mints demand."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa

from decoy_engine.internal.remap_pairing import RemapPairing, remap_key_classes


def pairing_for(edge: Any, types: list[pa.DataType] | None = None) -> RemapPairing:
    """A pairing for `edge` whose parent and child keys share `types` (default: text)."""
    columns = tuple(edge.parent_columns)
    child_columns = tuple(getattr(edge, "child_columns", columns))
    shared = list(types) if types else [pa.string()] * len(columns)
    stand_in = SimpleNamespace(
        parent_table=edge.parent_table,
        parent_columns=columns,
        child_table=getattr(edge, "child_table", "child"),
        child_columns=child_columns,
    )
    return remap_key_classes(stand_in, [(edge.parent_table, shared)], shared)  # type: ignore[arg-type]


def child_pairing(edge: Any, child: pa.Table) -> RemapPairing:
    """A pairing for `edge` over the child table's own key column types."""
    return pairing_for(edge, [child.schema.field(c).type for c in edge.child_columns])
