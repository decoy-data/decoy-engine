"""The source anchors a strategy reads from its own provider config.

Plan-level column access and execution ingestion both import these, so they sit below both layers.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine.config import generate_columns_of


def group_by_sibling(provider_config: Mapping[str, Any] | None) -> str | None:
    """The `group_by` sibling a `group_key` column names, or None. The one reading of that key:
    an empty or non-string value is never a real column (the plan walker and unified admission
    both go through here)."""
    group_by = (provider_config or {}).get("group_by")
    return group_by if isinstance(group_by, str) and group_by else None


def source_anchor_sibling(strategy: str, provider_config: Mapping[str, Any] | None) -> str | None:
    """The sibling a strategy reads at its immutable SOURCE value, or None.

    The one declaration of a source anchor (`date_shift` `group_by`, `joint_mask` `key_by`).
    Lossless ingestion here and the pre-mask snapshot in `_column_access` both go through it, so
    an anchor cannot be snapshotted yet rounded on ingestion, or the other way round.
    """
    if strategy == "date_shift":
        return group_by_sibling(provider_config)
    if strategy == "joint_mask":
        key_by = (provider_config or {}).get("key_by")
        return key_by if isinstance(key_by, str) and key_by else None
    return None


def windowed_date_anchor(provider_config: Mapping[str, Any] | None) -> str | None:
    """The anchor column a `windowed_date` entry reads, or None when it names none. A missing,
    empty or non-string anchor is no date read; no caller subscripts the key."""
    anchor = (provider_config or {}).get("anchor")
    return anchor if isinstance(anchor, str) and anchor else None


def column_names_of(table_entry: Mapping[str, Any]) -> set[str]:
    """Every named column of the table, those it masks and those it generates."""
    entries = [*(table_entry.get("columns") or []), *generate_columns_of(table_entry)]
    return {
        str(entry["name"]) for entry in entries if isinstance(entry, dict) and entry.get("name")
    }


__all__ = [
    "column_names_of",
    "group_by_sibling",
    "source_anchor_sibling",
    "windowed_date_anchor",
]
