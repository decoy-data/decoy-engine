"""The names a reference to a column of the same table can use."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine.config import generate_columns_of

__all__ = ["column_names_of"]


def column_names_of(table_entry: Mapping[str, Any]) -> set[str]:
    """Every named column of the table, those it masks and those it generates."""
    entries = [*(table_entry.get("columns") or []), *generate_columns_of(table_entry)]
    return {
        str(entry["name"]) for entry in entries if isinstance(entry, dict) and entry.get("name")
    }
