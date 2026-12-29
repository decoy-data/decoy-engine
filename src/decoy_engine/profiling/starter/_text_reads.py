"""Which source columns a starter config reads as text.

Decoy keys the number 7 and the text `7` differently. A CSV file gives an ID as text and a Parquet
file can hold it as an integer, so `hash` gives the two files two tokens for one ID. The starter
therefore names each integer column of a Parquet file that it hashes in `read_as_text` of its
source. It does so for one file alone too: a second run over the other file cannot ask the first.

Only integers: the scan does not record the scale of a decimal, so it cannot tell that every value
is whole. A hashed decimal gets a note that names the line instead. The lines follow the strategies of the config, so a review writes them again from its
final entries. A line that the user wrote stays: the scan reads that column as text, so it is not
in `whole_number_columns`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from enum import Enum
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.read_as_text import READ_AS_TEXT_KEY, read_as_text_columns

if TYPE_CHECKING:
    from decoy_engine.profiling.scan_set import ScanSet

__all__ = ["TextRead", "stored_numbers", "text_read", "whole_number_columns", "write_text_reads"]

Slot = tuple[str, str]
_DECIMALS = (ColumnShape.DECIMAL, ColumnShape.DECIMAL_WIDE)


class TextRead(Enum):
    """What a starter does about `read_as_text` for one column."""

    NO = "nothing to say"
    WRITTEN = "the line is written"
    LEFT_TO_USER = "a hashed decimal: the note names the line"


def stored_numbers(scan: ScanSet) -> dict[Slot, ColumnShape]:
    """The `(table, column)` slots that a Parquet source stores as integers or decimals."""
    return {
        (table.name, stats.name): stats.shape
        for table in scan.tables
        if table.descriptor.get("format") == "parquet"
        for stats in table.profile.fields
        if stats.shape is ColumnShape.INTEGER or stats.shape in _DECIMALS
    }


def whole_number_columns(stored: Mapping[Slot, ColumnShape]) -> frozenset[Slot]:
    return frozenset(slot for slot, shape in stored.items() if shape is ColumnShape.INTEGER)


def text_read(stored: Mapping[Slot, ColumnShape], slot: Slot, entry: Mapping[str, Any]) -> TextRead:
    """What the column of `slot`, masked by `entry`, needs."""
    if slot not in stored or not _is_hashed(entry):
        return TextRead.NO
    return TextRead.LEFT_TO_USER if stored[slot] in _DECIMALS else TextRead.WRITTEN


def _is_hashed(entry: Mapping[str, Any]) -> bool:
    return entry.get("strategy") == "hash"


def write_text_reads(config: dict[str, Any], whole: Collection[Slot]) -> None:
    """Set `read_as_text` of each source in `config` from the entries of its table."""
    for table in config["tables"]:
        name, source = table["name"], config["sources"].get(table["name"])
        if source is None:
            continue
        lines = [c for c in read_as_text_columns(source) if (name, c) not in whole]
        lines += [
            c["name"] for c in table["columns"] if (name, c["name"]) in whole and _is_hashed(c)
        ]
        if lines:
            source[READ_AS_TEXT_KEY] = lines
        else:
            source.pop(READ_AS_TEXT_KEY, None)
