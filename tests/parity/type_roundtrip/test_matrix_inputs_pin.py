"""The round-trip matrix stays green when a source cell or a strategy option changes, so its
inputs are pinned here: a moved or edited builder must not alter what the matrix measures."""

from __future__ import annotations

import hashlib

from tests.parity.type_roundtrip.test_type_roundtrip_matrix import SIBLING_CELLS, _cells

PINNED = "4b2614fbb242e0f80bec9970b6dbbdbecb6a404d9b1d929d8aeab51444a2248b"


def _inputs_digest() -> str:
    """SHA-256 over the source tables (types and cells), siblings, entries and cell keys."""
    tables: dict[tuple[str, bool], str] = {}
    entries: dict[str, str] = {}
    keys: list[str] = []
    for cell, entry, table in _cells():
        keys.append(cell.key)
        entries[cell.strategy] = repr(entry)
        tables[cell.source, cell.null] = repr(
            [(f.name, str(f.type), table.column(f.name).to_pylist()) for f in table.schema]
        )
    parts = [repr(sorted(tables.items())), repr(SIBLING_CELLS), repr(sorted(entries.items()))]
    parts.append(repr(sorted(keys)))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def test_the_matrix_inputs_are_the_pinned_ones() -> None:
    assert _inputs_digest() == PINNED
