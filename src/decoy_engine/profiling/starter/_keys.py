"""Shared key rule of the starter config: one scan decides which column names are one key.

A key-named column (last word `id`, `key`, `uuid` or `guid`) that appears in two or more scanned
tables gets `hash` in one namespace in each of them, the keyed-pseudonym join of SDV's HMA1 (same
key in, same token out) and the same-name pairing of SDV's `column_name_match`. Any other shared
name joins the same way when one table's column was recognised by its values and hashed, and the
others would be redacted by default. Text digits and whole numbers join by declaring the text copy
`logical_type: integer` (F06 declared casting), so both reach `hash` as integers. The rules read
names, stored types and the scan's readings, never a value, and declare no relationship.
`_starter_config` builds the suggestion; this module only says what to write and why. It is also
the one place a namespace is taken from a column name.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any, NamedTuple, get_args

from decoy_engine.config import NAMESPACE_PLACEHOLDER_PREFIX
from decoy_engine.config._namespaces import COMPUTED_NAMESPACE_MARKER, engine_namespace
from decoy_engine.contracts.column_shape import NOT_HASHABLE_SHAPES, ColumnShape
from decoy_engine.contracts.declared_casting import IntegerAscii
from decoy_engine.profiling._starter_inference import ELIGIBLE_SHAPES, joined_name, key_named
from decoy_engine.profiling.scan_set import ScanSet

__all__ = [
    "KeyRules",
    "Own",
    "SharedKey",
    "formats_allowed",
    "join_claim",
    "key_rules",
    "reserved_renames",
]

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# These name each table's own key, so they are never one shared key.
GENERIC_NAME = re.compile(r"id|key|uuid|guid|pk|rowid")
# A member needs a shape on `ELIGIBLE_SHAPES`, and a group one stored type: text digits and the
# same integer get different tokens.
ALLOWED_FORMATS = frozenset({"csv", "parquet"})
_FALLBACK_PREFIX = "key-"
_LISTED = 4

_HEAD = (
    "Likely shared key: {columns} have the same column name{parent}. hash with one namespace "
    "keeps the join after masking; the scan suggested "
)
_TAIL = ". Check the relationship. Change this line if the columns are not related."
# The id is read from its contract, so the format names stay in the contract and the catalog.
_INTEGER_FORMAT = get_args(IntegerAscii.model_fields["id"].annotation)[0]
_WHOLE_NUMBERS: Mapping[str, Any] = MappingProxyType(
    {"logical_type": "integer", "parse_format": {"id": _INTEGER_FORMAT}}
)
_CAST = (
    "It is text here and whole numbers in another table, so it is declared as integer and equal "
    "numbers get equal tokens. The run stops on a cell that is not a whole number."
)
# The longest value of a column that may hold references, as long as a SHA-256 in hex.
_REFERENCE_LENGTH = 64
_APART = (
    "{text} is text and {whole} holds whole numbers under one name, so equal ids do not get equal "
    "tokens: {advice}, or declare logical_type: integer with parse_format {{id: {format}}} on the "
    "text column if no id has a leading zero, a plus sign, -0 or a space."
)
_SCAN_WHOLE = "scan the whole file and run decoy init again"
_WRITE_PLAIN = "write every id as plain digits and run decoy init again"
_NOT_HASHABLE = (
    "This looks like a key{shared}, but it is stored as {shape} and hash cannot read that type, "
    "so the key is not kept. Store the key as text or as a whole number, then run decoy init "
    "again."
)


@dataclass(frozen=True)
class SharedKey:
    """One group of same-named key columns that share a namespace.

    `columns` are `(table, column)` pairs in scan order. A group forms only when its members
    span two or more tables, all read and write csv or parquet, and share one stored shape (text
    or integer), the cases whose `hash` bytes are known to match.
    """

    namespace: str
    columns: tuple[tuple[str, str], ...]


class Own(NamedTuple):
    """What a column gets on its own: the strategy, whether it was recognised by its values
    only, and whether it is the default `redact` that no detector or model decided."""

    strategy: str
    values_only: bool
    fallback: bool


@dataclass(frozen=True)
class KeyCall:
    """What the rules say about one column. `namespace` set: write `hash` in it, and the note
    lead is `head + suggested + tail`. `namespace` None: the column is a key `hash` cannot read,
    and `head` is the sentence to add to its note. `members` are the group (namespace call) or the
    other copies of the key (not hashable, with the stored `shape`), for the short note.
    `fields` are extra column entry members and `after` the sentence about them, which is not
    part of the claim; `keep_lead` keeps the column's own advice too."""

    namespace: str | None
    head: str
    tail: str = ""
    members: tuple[tuple[str, str], ...] = ()
    shape: str = ""
    fields: Mapping[str, Any] = field(default_factory=dict)
    keep_lead: bool = False
    after: str = ""


@dataclass(frozen=True)
class KeyRules:
    groups: tuple[SharedKey, ...]
    calls: Mapping[tuple[str, str], KeyCall]
    # column name -> the namespace it gets, for the names that are reserved.
    renamed: Mapping[str, str]
    # slot -> a sentence for the long note of a column that joins no group.
    warnings: Mapping[tuple[str, str], str] = field(default_factory=dict)

    def call(self, table: str, column: str) -> KeyCall | None:
        return self.calls.get((table, column))


def key_rules(
    scan: ScanSet,
    declared: Mapping[tuple[str, str], tuple[str, bool]],
    targets: Mapping[str, Mapping[str, Any]],
    own: Callable[[Any, Any], Own] | None = None,
) -> KeyRules:
    """The groups of `scan` and the call for each member column.

    `declared` maps the (table, column) slots of declared relationships to their namespace and
    placeholder flag: a name group that holds one slot is dropped, so declared input wins, and
    no inferred group takes a declared namespace. `targets` are the allocated targets: a member
    whose source or target format is not on the allowlist stays out of every group. `own` says
    what a column gets by itself; without it only key-named columns of one stored type group.
    """
    declared_slots = set(declared)
    eligible = {
        t.name for t in scan.tables if formats_allowed(t.descriptor, targets.get(t.name, {}))
    }
    names: dict[str, list[tuple[str, Any]]] = {}
    for scanned in scan.tables:
        for stats in scanned.profile.fields:
            name = joined_name(stats.name)
            if name is not None and not GENERIC_NAME.fullmatch(name):
                names.setdefault(name, []).append((scanned.name, stats))
    columns = {f.name for t in scan.tables for f in t.profile.fields}
    spaces = _Namespaces((ns for ns, _ in declared.values()), columns)
    renamed = {c: spaces.take(c) for c in sorted(columns) if _reserved(c)}
    scanned_by = {t.name: t for t in scan.tables}
    groups: list[SharedKey] = []
    calls: dict[tuple[str, str], KeyCall] = {}
    warnings: dict[tuple[str, str], str] = {}
    for members in names.values():
        slots = [(t, s.name) for t, s in members]
        if len({t for t, _ in members}) < 2 or declared_slots.intersection(slots):
            continue
        keyed = any(key_named(s.name) for _, s in members)
        for table, stats in members if keyed else ():
            if stats.shape in NOT_HASHABLE_SHAPES:
                copies = tuple(s for s in slots if s != (table, stats.name))
                shared = f" shared with {_listed([f'{t}.{c}' for t, c in copies])}"
                sentence = _NOT_HASHABLE.format(shared=shared, shape=stats.shape.value)
                calls[(table, stats.name)] = KeyCall(
                    None, sentence, members=copies, shape=stats.shape.value
                )
        usable = [(t, s) for t, s in members if t in eligible and s.shape in ELIGIBLE_SHAPES]
        owns = {(t, s.name): own(scanned_by[t], s) for t, s in usable} if own else {}
        if not keyed:
            usable = [
                (t, s)
                for t, s in usable
                if (o := owns.get((t, s.name)))
                and (o.values_only or (o.fallback and _reference_like(s)))
            ]
            if not any(owns[(t, s.name)].values_only for t, s in usable):
                continue
        shapes = {s.shape for _, s in usable}
        if len({t for t, _ in usable}) < 2 or (
            keyed and not any(key_named(s.name) for _, s in usable)
        ):
            continue
        cast: set[tuple[str, str]] = set()
        if len(shapes) > 1:
            text = [(t, s) for t, s in usable if s.shape is ColumnShape.TEXT]
            hashes = all(
                (o := owns.get((t, s.name))) and (o.strategy == "hash" or o.fallback)
                for t, s in usable
            )
            if not hashes:
                continue
            unsure = [t for t, s in text if not _whole_numbers(scanned_by[t], s)]
            if unsure:
                if any(s.inferred_type == "integer" for t, s in text if t in unsure):
                    said = _apart(scanned_by, usable)
                    warnings.update({(t, s.name): said for t, s in usable})
                continue
            cast = {(t, s.name) for t, s in text}
        elif not keyed and not any(owns[(t, s.name)].fallback for t, s in usable):
            continue  # every member already hashes in the namespace of its name
        used = [(t, s.name) for t, s in usable]
        namespace = renamed.get(usable[0][1].name) or spaces.take(usable[0][1].name)
        groups.append(SharedKey(namespace, tuple(used)))
        head, tail = _claim_parts(used, [t for t, s in usable if s.is_likely_unique])
        call = KeyCall(namespace, head, tail, members=tuple(used), keep_lead=not keyed)
        for slot in used:
            calls[slot] = (
                replace(call, fields=_WHOLE_NUMBERS, after=_CAST) if slot in cast else call
            )
    return KeyRules(
        tuple(groups),
        MappingProxyType(calls),
        MappingProxyType(renamed),
        MappingProxyType(warnings),
    )


def _whole_numbers(table: Any, stats: Any) -> bool:
    """Whether the whole table was read and each cell of this column is a plain whole number."""
    return (
        table.profile.basis == "whole"
        and stats.inferred_type == "integer"
        and stats.name in table.plain_number_columns
    )


def _reference_like(stats: Any) -> bool:
    """Whether no value of the column is longer than a reference. A number has no length."""
    return stats.max_length is None or stats.max_length <= _REFERENCE_LENGTH


def _apart(scanned_by: Mapping[str, Any], usable: list[tuple[str, Any]]) -> str:
    """The sentence for same-named text and whole-number columns that cannot be joined."""
    text, whole = (
        _listed([f"{t}.{s.name}" for t, s in usable if s.shape is shape])
        for shape in (ColumnShape.TEXT, ColumnShape.INTEGER)
    )
    sampled = any(
        scanned_by[t].profile.basis != "whole" for t, s in usable if s.shape is ColumnShape.TEXT
    )
    advice = _SCAN_WHOLE if sampled else _WRITE_PLAIN
    return _APART.format(text=text, whole=whole, advice=advice, format=_INTEGER_FORMAT)


def _claim_parts(members: list[tuple[str, str]], unique_in: list[str]) -> tuple[str, str]:
    """The text before and after the strategy word of a join claim."""
    parent = f", and the values look unique in {unique_in[0]}" if len(unique_in) == 1 else ""
    columns = _listed([f"{t}.{c}" for t, c in members])
    return _HEAD.format(columns=columns, parent=parent), _TAIL


def join_claim(members: list[tuple[str, str]], unique_in: list[str], suggested: str) -> str:
    """The join claim of a note for the group `members` (`unique_in`: tables whose member looks
    unique), one line. The only place a claim is written, so a review can write it from the final
    membership without editing any other note text."""
    head, tail = _claim_parts(members, unique_in)
    return _CONTROL.sub(" ", f"{head}{suggested}{tail}")


def formats_allowed(source: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """Whether a key read from `source` and written to `target` can be hashed."""
    return _allowed(source.get("format")) and _allowed(target.get("format"))


def _allowed(fmt: object) -> bool:
    # A malformed format is not a string; config validation reports it, so it is not eligible.
    return isinstance(fmt, str) and fmt in ALLOWED_FORMATS


def _listed(names: list[str]) -> str:
    if len(names) <= _LISTED:
        return ", ".join(names)
    return f"{', '.join(names[:_LISTED])}, and {len(names) - _LISTED} more"


def _reserved(name: str) -> bool:
    return engine_namespace(name) or name.startswith(NAMESPACE_PLACEHOLDER_PREFIX)


def reserved_renames(columns: set[str]) -> dict[str, str]:
    """The namespace of each name in `columns` that a config may not use as one."""
    spaces = _Namespaces((), columns)
    return {c: spaces.take(c) for c in sorted(columns) if _reserved(c)}


class _Namespaces:
    """The one allocator of inferred namespaces: no two groups, and no declared relationship,
    share one, and none is reserved for the engine or for the placeholder."""

    def __init__(self, taken: Iterable[str], column_names: set[str]) -> None:
        self._used = set(taken)
        self._columns = column_names

    def take(self, column: str) -> str:
        fallback = _reserved(column)
        safe = column.replace(COMPUTED_NAMESPACE_MARKER, "-computed-")
        base = f"{_FALLBACK_PREFIX}{safe}" if fallback else column
        candidate, n = base, 1
        while candidate in self._used or (fallback and candidate in self._columns):
            n += 1
            candidate = f"{base}-{n}"
        self._used.add(candidate)
        return candidate
