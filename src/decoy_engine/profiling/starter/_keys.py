"""Shared key rule of the starter config: one scan decides which column names are one key.

A key-named column (last word `id`, `key`, `uuid` or `guid`) that appears in two or more scanned
tables gets `hash` in one namespace in each of them, the keyed-pseudonym join of SDV's HMA1 (same
key in, same token out) and the same-name pairing of SDV's `column_name_match`. The rule reads
names and stored types only, never a value, and declares no relationship. `_starter_config`
builds the suggestion; this module only says what to write and why.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from decoy_engine.config import NAMESPACE_PLACEHOLDER_PREFIX
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.profiling.features import tokenize_header
from decoy_engine.profiling.scan_set import ScanSet

__all__ = ["KeyRules", "SharedKey", "key_rules"]

KEY_WORD = re.compile(r"id|key|uuid|guid")
# These name each table's own key, so they are never one shared key.
GENERIC_NAME = re.compile(r"id|key|uuid|guid|pk|rowid")
# `hash` encodes text and integers of any width to the same bytes; nothing else is on this list.
CONFIRMED_FAMILIES = (frozenset({ColumnShape.TEXT}), frozenset({ColumnShape.INTEGER}))
CONFIRMED_SHAPES = frozenset().union(*CONFIRMED_FAMILIES)
# The canonicalizer raises on both, so `hash` fails the run.
NOT_HASHABLE_SHAPES = frozenset({ColumnShape.FLOAT, ColumnShape.TIMESTAMP_NAIVE})
# A fixed-width column is scanned as text whatever its layout type, and the hash token (64
# characters) does not fit the layout copied to the target, so it never joins a group.
_FIXED_WIDTH = "fixed_width"
_FALLBACK_PREFIX = "key-"
_LISTED = 4

_CONFIRMED_HEAD = (
    "Likely shared key: {columns} have the same column name{parent}. hash with one namespace "
    "keeps the join after masking; the scan suggested "
)
_UNCONFIRMED_HEAD = (
    "Likely shared key: {columns} have the same column name{parent}. They get hash with one "
    "namespace, but the scan could not confirm that the join is kept: the stored types are "
    "{types}. Run the pipeline on a sample and check that the masked keys match. The scan "
    "suggested "
)
_TAIL = ". Check the relationship. Change this line if the columns are not related."
_UNCONFIRMED_TAIL = ". Change this line if the columns are not related."
_NOT_HASHABLE = (
    "This looks like a key{shared}, but it is stored as {shape} and hash cannot read that type, "
    "so the key is not kept. Store the key as text or as a whole number, then run decoy init "
    "again."
)


@dataclass(frozen=True)
class SharedKey:
    """One group of same-named key columns that share a namespace.

    `columns` are `(table, column)` pairs in scan order. `confirmed` is true only when every
    member is stored as text, or every member as an integer: the two cases whose `hash` bytes
    are known to match. Any other mix still shares the namespace, and the note says so.
    """

    namespace: str
    columns: tuple[tuple[str, str], ...]
    confirmed: bool


@dataclass(frozen=True)
class KeyCall:
    """What the rules say about one column. `namespace` set: write `hash` in it, and the note
    lead is `head + suggested + tail`. `namespace` None: the column is a key `hash` cannot read,
    and `head` is the sentence to add to its note."""

    namespace: str | None
    head: str
    tail: str = ""


@dataclass(frozen=True)
class KeyRules:
    groups: tuple[SharedKey, ...]
    calls: Mapping[tuple[str, str], KeyCall]

    def call(self, table: str, column: str) -> KeyCall | None:
        return self.calls.get((table, column))


def key_rules(scan: ScanSet, declared: Mapping[tuple[str, str], tuple[str, bool]]) -> KeyRules:
    """The groups of `scan` and the call for each member column.

    `declared` maps the (table, column) slots of declared relationships to their namespace and
    placeholder flag: a name group that holds one slot is dropped, so declared input wins, and
    no inferred group takes a declared namespace.
    """
    declared_slots = set(declared)
    names: dict[str, list[tuple[str, Any]]] = {}
    for scanned in scan.tables:
        if scanned.descriptor.get("format") == _FIXED_WIDTH:
            continue
        for stats in scanned.profile.fields:
            name = _joined(stats.name)
            if name is not None and not GENERIC_NAME.fullmatch(name):
                names.setdefault(name, []).append((scanned.name, stats))
    spaces = _Namespaces(
        (ns for ns, _ in declared.values()), {f.name for t in scan.tables for f in t.profile.fields}
    )
    groups: list[SharedKey] = []
    calls: dict[tuple[str, str], KeyCall] = {}
    for members in names.values():
        slots = [(t, s.name) for t, s in members]
        if (
            len({t for t, _ in members}) < 2
            or not any(_key_named(s.name) for _, s in members)
            or declared_slots.intersection(slots)
        ):
            continue
        usable = [(t, s) for t, s in members if s.shape not in NOT_HASHABLE_SHAPES]
        formed = len({t for t, _ in usable}) >= 2
        for table, stats in members:
            if stats.shape in NOT_HASHABLE_SHAPES:
                others = [f"{t}.{c}" for t, c in slots if (t, c) != (table, stats.name)]
                shared = f" shared with {_listed(others)}"
                sentence = _NOT_HASHABLE.format(shared=shared, shape=stats.shape.value)
                calls[(table, stats.name)] = KeyCall(None, sentence)
        if not formed:
            continue
        shapes = [s.shape for _, s in usable]
        confirmed = any(all(s in family for s in shapes) for family in CONFIRMED_FAMILIES)
        used = [(t, s.name) for t, s in usable]
        namespace = spaces.take(usable[0][1].name)
        groups.append(SharedKey(namespace, tuple(used), confirmed))
        parents = [t for t, s in usable if s.is_likely_unique]
        text = {
            "columns": _listed([f"{t}.{c}" for t, c in used]),
            "parent": f", and the values look unique in {parents[0]}" if len(parents) == 1 else "",
            "types": ", ".join(f"{t}: {s.shape.value}" for t, s in usable),
        }
        head = (_CONFIRMED_HEAD if confirmed else _UNCONFIRMED_HEAD).format(**text)
        call = KeyCall(namespace, head, _TAIL if confirmed else _UNCONFIRMED_TAIL)
        for slot in used:
            calls[slot] = call
    return KeyRules(tuple(groups), MappingProxyType(calls))


def _joined(name: str) -> str | None:
    """The name's words joined and lower-cased, or None for a name with a `.` or `/`."""
    if "." in name or "/" in name:
        return None
    return "".join(tokenize_header(name)) or None


def _key_named(name: str) -> bool:
    words = tokenize_header(name)
    return bool(words) and bool(KEY_WORD.fullmatch(words[-1])) and _joined(name) is not None


def _listed(names: list[str]) -> str:
    if len(names) <= _LISTED:
        return ", ".join(names)
    return f"{', '.join(names[:_LISTED])}, and {len(names) - _LISTED} more"


class _Namespaces:
    """The one allocator of inferred namespaces: no two groups, and no declared relationship,
    share one, and none starts with the reserved placeholder prefix."""

    def __init__(self, taken: Iterable[str], column_names: set[str]) -> None:
        self._used = set(taken)
        self._columns = column_names

    def take(self, column: str) -> str:
        fallback = column.startswith(NAMESPACE_PLACEHOLDER_PREFIX)
        base = f"{_FALLBACK_PREFIX}{column}" if fallback else column
        candidate, n = base, 1
        while candidate in self._used or (fallback and candidate in self._columns):
            n += 1
            candidate = f"{base}-{n}"
        self._used.add(candidate)
        return candidate
