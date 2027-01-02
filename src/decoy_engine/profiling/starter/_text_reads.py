"""Which source columns a starter config reads as text.

Decoy keys the number 7 and the text `7` differently. A CSV file gives an ID as text and a Parquet
file can hold it as an integer, so `hash` gives the two files two tokens for one ID. The starter
therefore names each integer column of a Parquet file that it hashes in `read_as_text` of its
source. It does so for one file alone too: a second run over the other file cannot ask the first.

`write_lines` reads the final config, so a starter and its review take one decision:

- The keys that declared relationships connect are read in one way, column by column. If one of
  them must stay a number, all of them do: a line on one end only would stop the join.
- A decimal needs no line. `hash` reads its digits, so without decimal places it has the token of
  the same text. An integer in a fixed-width file stays a number: its layout gives its type.
- A number that a condition, a transform or a subset names gets no new line. The comparison there
  is one with a number, and with the line the config would be refused.

A starter owns only the lines that it wrote (`TextReads.written`). An entry of the user stays as
it is.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.declared_casting import MAX_PRECISION
from decoy_engine.contracts.read_as_text import READ_AS_TEXT_KEY
from decoy_engine.expressions import when_columns
from decoy_engine.expressions._expression_types import columns_read

if TYPE_CHECKING:
    from decoy_engine.profiling.scan_set import ScanSet

__all__ = [
    "Stored",
    "TextRead",
    "TextReads",
    "read_as_numbers",
    "stored_numbers",
    "write_lines",
]

Slot = tuple[str, str]


class Stored(Enum):
    """How a source stores a column of numbers."""

    WHOLE = "integers in a Parquet file, which read_as_text takes"
    DECIMAL = "decimals in a Parquet file"
    FIXED = "numbers that no setting reads as text"


class TextRead(Enum):
    """What a starter does about `read_as_text` for one hashed column of numbers."""

    WRITTEN = "the line is written"
    DECIMAL = "a decimal: hash reads its digits"
    IN_A_CONDITION = "the config compares this column with a number"
    LIKE_ITS_PEERS = "a related key stays a number, so this one does too"


@dataclass(frozen=True)
class TextReads:
    """What a review needs to decide again: how the scan found each column of numbers, and the
    lines that the starter wrote."""

    stored: Mapping[Slot, Stored] = field(default_factory=lambda: MappingProxyType({}))
    written: frozenset[Slot] = frozenset()
    # (places, whether `decimal/plain/v1` can declare the values read) of each Parquet decimal.
    decimals: Mapping[Slot, tuple[int, bool]] = field(default_factory=lambda: MappingProxyType({}))

    @classmethod
    def of(cls, scan: ScanSet) -> TextReads:
        """What `scan` says about its columns of numbers, before a starter writes a line."""
        decimals = {
            (table.name, column): (places, places > 0 and places + digits <= MAX_PRECISION)
            for table in scan.tables
            for column, (_, places, _, digits) in table.decimal_columns.items()
        }
        return cls(stored_numbers(scan), decimals=MappingProxyType(decimals))


def stored_numbers(scan: ScanSet) -> dict[Slot, Stored]:
    found: dict[Slot, Stored] = {}
    for table in scan.tables:
        parquet = table.descriptor.get("format") == "parquet"
        by_layout = _layout_numbers(table.descriptor)
        for stats in table.profile.fields:
            kind = Stored.FIXED if stats.name in by_layout else _stored(stats.shape, parquet)
            if kind is not None:
                found[(table.name, stats.name)] = kind
    return found


def _layout_numbers(descriptor: Mapping[str, Any]) -> set[str]:
    """The columns that a fixed-width layout reads as numbers. The scan calls every column of
    such a file text, but a run reads it by its layout."""
    if descriptor.get("format") != "fixed_width":
        return set()
    columns = (descriptor.get("layout") or {}).get("columns") or ()
    return {c["name"] for c in columns if c.get("type") in ("int", "float")}


def _stored(shape: ColumnShape, parquet: bool) -> Stored | None:
    if shape is ColumnShape.INTEGER:
        return Stored.WHOLE if parquet else Stored.FIXED
    if shape in (ColumnShape.DECIMAL, ColumnShape.DECIMAL_WIDE):
        return Stored.DECIMAL if parquet else Stored.FIXED
    return Stored.FIXED if shape is ColumnShape.FLOAT else None


def write_lines(config: dict[str, Any], reads: TextReads) -> tuple[TextReads, dict[Slot, TextRead]]:
    """Set `read_as_text` of each source. Gives back which lines are ours, and what each hashed
    column of numbers got."""
    decided = _decide(config, reads)
    written: set[Slot] = set()
    for table in config["tables"]:
        name, source = table["name"], config["sources"].get(table["name"])
        if source is None:
            continue
        ours = [
            c["name"]
            for c in table["columns"]
            if decided.get((name, c["name"])) is TextRead.WRITTEN
        ]
        written |= {(name, column) for column in ours}
        before = list(source.get(READ_AS_TEXT_KEY) or ())
        lines = [c for c in before if (name, c) not in reads.written or c in ours]
        lines += [c for c in ours if c not in lines]
        if lines and lines != before:
            source[READ_AS_TEXT_KEY] = lines
        elif before and not lines:
            del source[READ_AS_TEXT_KEY]
    return dataclasses.replace(reads, written=frozenset(written)), decided


def read_as_numbers(config: Mapping[str, Any], reads: TextReads) -> set[Slot]:
    """The columns of numbers that a run of `config` reads as numbers."""
    lines = _lines(config)
    return {slot for slot in reads.stored if slot not in lines}


def _lines(config: Mapping[str, Any]) -> set[Slot]:
    return {
        (table, column)
        for table, source in config["sources"].items()
        for column in source.get(READ_AS_TEXT_KEY) or ()
    }


def _decide(config: Mapping[str, Any], reads: TextReads) -> dict[Slot, TextRead]:
    """What each hashed column of numbers in `config` gets. A column that the user reads as text
    is no number here."""
    own = _lines(config) - reads.written
    numbers = {slot: kind for slot, kind in reads.stored.items() if slot not in own}
    hashed = {
        (table["name"], column["name"])
        for table in config["tables"]
        for column in table["columns"]
        if column.get("strategy") == "hash"
    }
    compared = _compared(config) - reads.written
    related = _connected(config)
    out: dict[Slot, TextRead] = {}
    for slot in hashed & numbers.keys():
        group = [s for s in related.get(slot, {slot}) if s in numbers]
        if all(numbers[s] is Stored.WHOLE and s not in compared for s in group):
            out[slot] = TextRead.WRITTEN
        elif slot in compared and numbers[slot] is Stored.WHOLE:
            out[slot] = TextRead.IN_A_CONDITION
        elif len(group) > 1:
            out[slot] = TextRead.LIKE_ITS_PEERS
        elif numbers[slot] is Stored.DECIMAL:
            out[slot] = TextRead.DECIMAL
    return out


def _compared(config: Mapping[str, Any]) -> set[Slot]:
    """The columns that a `when`, a transform or a subset seed of `config` names. An expression
    that cannot be read may name any column of its table. A `when` that compares a column only
    with text leaves the column out: it wants the text read, not a number."""
    found: set[Slot] = set()
    for table in config["tables"]:
        named = [_condition_reads(c["when"]) for c in table["columns"] if c.get("when")]
        named += [
            columns_read(op["expression"])
            for op in table.get("transforms") or ()
            if op.get("expression")
        ]
        for reads in named:
            columns = reads if reads is not None else {c["name"] for c in table["columns"]}
            found |= {(table["name"], column) for column in columns}
    for seed in (config.get("subset") or {}).get("seeds") or ():
        judged = [p["column"] for p in seed.get("predicates") or ()]
        judged += (seed.get("key_columns") or ()) if seed.get("keys") else ()
        found |= {(seed["table"], column) for column in judged}
    return found


def _condition_reads(when: object) -> frozenset[str] | None:
    """The columns a `when` compares with something but text, by its own grammar; `None` for one
    that cannot be read."""
    named = when_columns(when)
    if named is None:
        return None
    return frozenset(
        c for c, values in named.items() if not all(isinstance(v, str) for v in values)
    )


def _connected(config: Mapping[str, Any]) -> dict[Slot, set[Slot]]:
    """Each key column with all the columns that relationships connect it to, itself included."""
    group_of: dict[Slot, set[Slot]] = {}
    for one, other in _pairs(config):
        joined = group_of.get(one, {one}) | group_of.get(other, {other})
        for slot in joined:
            group_of[slot] = joined
    return group_of


def _pairs(config: Mapping[str, Any]) -> Iterator[tuple[Slot, Slot]]:
    for relationship in config.get("relationships") or ():
        parent = relationship["parent"]
        for child in relationship["children"]:
            for key, reference in zip(parent["columns"], child["columns"], strict=False):
                yield (parent["table"], key), (child["table"], reference)
