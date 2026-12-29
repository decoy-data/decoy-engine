"""Which source columns a starter config reads as text.

Decoy keys the number 7 and the text `7` differently. A CSV file gives an ID as text and a Parquet
file can hold it as an integer, so `hash` gives the two files two tokens for one ID. The starter
therefore names each integer column of a Parquet file that it hashes in `read_as_text` of its
source. It does so for one file alone too: a second run over the other file cannot ask the first.

Only integers: the scan does not record the scale of a decimal, so it cannot tell that every value
is whole. The lines follow the strategies of the config, so a review writes them again from its
final entries. A line that the user wrote stays: the scan reads that column as text, so it is not
in `whole_number_columns`.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.read_as_text import READ_AS_TEXT_KEY, read_as_text_columns

if TYPE_CHECKING:
    from decoy_engine.profiling.scan_set import ScanSet

__all__ = ["reads_as_text", "whole_number_columns", "write_text_reads"]

Slot = tuple[str, str]


def whole_number_columns(scan: ScanSet) -> frozenset[Slot]:
    """The `(table, column)` slots that a Parquet source stores as integers."""
    return frozenset(
        (table.name, stats.name)
        for table in scan.tables
        if table.descriptor.get("format") == "parquet"
        for stats in table.profile.fields
        if stats.shape is ColumnShape.INTEGER
    )


def reads_as_text(slot: Slot, entry: Any, whole: Collection[Slot]) -> bool:
    """Whether the column of `slot`, masked by `entry`, gets the line."""
    return slot in whole and entry.get("strategy") == "hash"


def write_text_reads(config: dict[str, Any], whole: Collection[Slot]) -> None:
    """Set `read_as_text` of each source in `config` from the entries of its table."""
    for table in config["tables"]:
        name, source = table["name"], config["sources"].get(table["name"])
        if source is None:
            continue
        lines = [c for c in read_as_text_columns(source) if (name, c) not in whole]
        lines += [c["name"] for c in table["columns"] if reads_as_text((name, c["name"]), c, whole)]
        if lines:
            source[READ_AS_TEXT_KEY] = lines
        else:
            source.pop(READ_AS_TEXT_KEY, None)
