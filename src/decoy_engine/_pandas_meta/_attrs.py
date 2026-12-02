"""The `attrs` key a read-only conversion uses to name the columns it widened.

Here, below both the conversion and the file readers, so a reader can drop a stored copy of the
key without importing the conversion."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

WIDENED_ATTR: Final = "decoy_engine.widened_columns"


def stored_attrs(stored: Mapping[str, Any]) -> dict[str, Any]:
    """`attrs` read from a file, without a widened record: only a conversion may set one."""
    return {k: v for k, v in stored.items() if k != WIDENED_ATTR}
