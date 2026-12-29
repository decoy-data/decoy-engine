"""Shared key rule of the starter config: one scan decides which column names are one key.

A key-named column (last word `id`, `key`, `uuid` or `guid`) that appears in two or more scanned
tables gets `hash` in one namespace in each of them, the keyed-pseudonym join of SDV's HMA1 (same
key in, same token out) and the same-name pairing of SDV's `column_name_match`. The rule reads
names and stored types only, never a value, and declares no relationship. `_starter_config`
builds the suggestion; this module only says what to write and why.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from decoy_engine import reasons
from decoy_engine.config import NAMESPACE_PLACEHOLDER_PREFIX, PipelineConfigError
from decoy_engine.contracts.column_shape import NOT_HASHABLE_SHAPES, ColumnShape
from decoy_engine.profiling._starter_inference import (
    ELIGIBLE_SHAPES,
    joined_name,
    key_named,
    removed_kind,
)
from decoy_engine.profiling.scan_set import ScanSet
from decoy_engine.profiling.starter._text_reads import Stored, stored_numbers
from decoy_engine.safe_output import ConfigProblem

__all__ = [
    "KeyRules",
    "SharedKey",
    "declared_key_namespaces",
    "formats_allowed",
    "join_claim",
    "key_rules",
]

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# These name each table's own key, so they are never one shared key.
GENERIC_NAME = re.compile(r"id|key|uuid|guid|pk|rowid")
# A member needs a shape on `ELIGIBLE_SHAPES`, and a group one written form (`_written_form`): text
# digits, the same integer and the same decimal with places get different tokens.
ALLOWED_FORMATS = frozenset({"csv", "parquet"})
_FALLBACK_PREFIX = "key-"
_LISTED = 4

_HEAD = (
    "Likely shared key: {columns} have the same column name{parent}. hash with one namespace "
    "keeps the join after masking; the scan suggested "
)
_TAIL = ". Check the relationship. Change this line if the columns are not related."
_NOT_HASHABLE = (
    "This looks like a key{shared}, but it is stored as {shape} and hash cannot read that type, "
    "so the key is not kept. Store the key as text or as a whole number, then run decoy init "
    "again."
)


@dataclass(frozen=True)
class SharedKey:
    """One group of same-named key columns that share a namespace.

    `columns` are `(table, column)` pairs in scan order. A group forms only when its members
    span two or more tables, all read and write csv or parquet, and are read as one type (text, also
    an integer in `read_as_text`, or integer), the cases whose `hash` bytes are known to match.
    """

    namespace: str
    columns: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class KeyCall:
    """What the rules say about one column. `namespace` set: write `hash` in it, and the note
    lead is `head + suggested + tail`. `namespace` None: the column is a key `hash` cannot read,
    and `head` is the sentence to add to its note. `members` are the group (namespace call) or the
    other copies of the key (not hashable, with the stored `shape`), for the short note."""

    namespace: str | None
    head: str
    tail: str = ""
    members: tuple[tuple[str, str], ...] = ()
    shape: str = ""


@dataclass(frozen=True)
class KeyRules:
    groups: tuple[SharedKey, ...]
    calls: Mapping[tuple[str, str], KeyCall]

    def call(self, table: str, column: str) -> KeyCall | None:
        return self.calls.get((table, column))


def key_rules(
    scan: ScanSet,
    declared: Mapping[tuple[str, str], tuple[str, bool]],
    targets: Mapping[str, Mapping[str, Any]],
) -> KeyRules:
    """The groups of `scan` and the call for each member column.

    `declared` maps the (table, column) slots of declared relationships to their namespace and
    placeholder flag: a name group that holds one slot is dropped, so declared input wins, and
    no inferred group takes a declared namespace. `targets` are the allocated targets: a member
    whose source or target format is not on the allowlist stays out of every group. An
    integer column of a Parquet file is read as text once it is hashed, so it groups with text.
    """
    declared_slots = set(declared)
    eligible = {
        t.name for t in scan.tables if formats_allowed(t.descriptor, targets.get(t.name, {}))
    }
    stored = stored_numbers(scan)
    tables = {t.name: t for t in scan.tables}
    names: dict[str, list[tuple[str, Any]]] = {}
    for scanned in scan.tables:
        for stats in scanned.profile.fields:
            name = joined_name(stats.name)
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
            or not any(key_named(s.name) for _, s in members)
            or declared_slots.intersection(slots)
        ):
            continue
        for table, stats in members:
            if stats.shape in NOT_HASHABLE_SHAPES:
                copies = tuple(s for s in slots if s != (table, stats.name))
                shared = f" shared with {_listed([f'{t}.{c}' for t, c in copies])}"
                sentence = _NOT_HASHABLE.format(shared=shared, shape=stats.shape.value)
                calls[(table, stats.name)] = KeyCall(
                    None, sentence, members=copies, shape=stats.shape.value
                )
        forms = [
            (t, s, _written_form(s, stored.get((t, s.name)), tables[t].decimal_columns.get(s.name)))
            for t, s in members
            if t in eligible
            and s.shape in ELIGIBLE_SHAPES
            # The detectors decide first: a group never keeps what a column alone must remove.
            and not removed_kind(s, tables[t].model_hits.get(s.name, ()))
        ]
        usable = _one_group(forms)
        if not usable:
            continue
        used = [(t, s.name) for t, s in usable]
        namespace = spaces.take(usable[0][1].name)
        groups.append(SharedKey(namespace, tuple(used)))
        head, tail = _claim_parts(used, [t for t, s in usable if s.is_likely_unique])
        call = KeyCall(namespace, head, tail, members=tuple(used))
        for slot in used:
            calls[slot] = call
    return KeyRules(tuple(groups), MappingProxyType(calls))


def _written_form(
    stats: Any, stored: Stored | None, decimal: tuple[int, int, bool, int] | None
) -> ColumnShape | int | None:
    """How `hash` reads the values: as text (also an integer in `read_as_text`, and a decimal
    with no places), as integers, or as decimals with this many places. None: the source gives
    no places, so nothing can be said."""
    if stats.shape in (ColumnShape.DECIMAL, ColumnShape.DECIMAL_WIDE):
        return None if decimal is None else decimal[1] or ColumnShape.TEXT
    return ColumnShape.TEXT if stored is Stored.WHOLE else stats.shape


def _one_group(forms: list[tuple[str, Any, ColumnShape | int | None]]) -> list[tuple[str, Any]]:
    """The members of the one group among `forms`, or none. Decimals with places come second:
    they never join text or integers, so they must not end a group of those."""
    plain = [f for f in forms if isinstance(f[2], ColumnShape)]
    placed = [f for f in forms if isinstance(f[2], int)]
    for chosen in (plain, placed):
        if (
            len({t for t, _, _ in chosen}) >= 2
            and len({form for _, _, form in chosen}) == 1
            and any(key_named(s.name) for _, s, _ in chosen)
        ):
            return [(t, s) for t, s, _ in chosen]
    return []


def declared_key_namespaces(
    relationships: Sequence[Mapping[str, Any]],
) -> dict[tuple[str, str], tuple[str, bool]]:
    """(table, column) -> (namespace, is_placeholder) for every declared key column."""
    found: dict[tuple[str, str], tuple[str, bool]] = {}
    for position, rel in enumerate(relationships, start=1):
        declared = rel.get("namespace")
        placeholder = declared is None
        namespace = f"{NAMESPACE_PLACEHOLDER_PREFIX}{position}" if placeholder else str(declared)
        ends = [rel["parent"], *rel["children"]]
        for end in ends:
            for column in end["columns"]:
                slot = (end["table"], column)
                if slot in found and found[slot][0] != namespace:
                    raise PipelineConfigError.from_problems(
                        [
                            ConfigProblem(
                                str(reasons.config.NAMESPACE_AMBIGUITY),
                                f"relationships[{position - 1}]",
                                "A key column is named by two relationships with different "
                                "namespaces.",
                            )
                        ],
                        prefix="starter config input is invalid",
                    )
                found[slot] = (namespace, placeholder)
    return found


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
