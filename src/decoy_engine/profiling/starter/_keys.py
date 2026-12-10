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
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from decoy_engine.config import NAMESPACE_PLACEHOLDER_PREFIX
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.contracts.distribution_behavior import distribution_behavior_for
from decoy_engine.profiling.features import tokenize_header
from decoy_engine.profiling.scan_set import ScanSet

__all__ = ["KeyRules", "SharedKey", "join_claim", "key_rules"]

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
KEY_WORD = re.compile(r"id|key|uuid|guid")
# These name each table's own key, so they are never one shared key.
GENERIC_NAME = re.compile(r"id|key|uuid|guid|pk|rowid")
# `hash` encodes text and integers of any width to the same bytes, and a 64-character token fits
# a csv or parquet target. A member is eligible only on this allowlist, never by exclusion.
ELIGIBLE_SHAPES = frozenset({ColumnShape.TEXT, ColumnShape.INTEGER})
ALLOWED_FORMATS = frozenset({"csv", "parquet"})
# The canonicalizer raises on both, so `hash` fails the run.
NOT_HASHABLE_SHAPES = frozenset({ColumnShape.FLOAT, ColumnShape.TIMESTAMP_NAIVE})
_FALLBACK_PREFIX = "key-"
_LISTED = 4
# A strategy with one of these labels maps different keys to one output, so a key never keeps it.
KEY_DESTROYING = frozenset({"coarsens", "collapses"})
# The one strategy a unique key loses to `hash`: it writes a constant, so nothing joins through it.
_REPLACEABLE = "redact"

_HEAD = (
    "Likely shared key: {columns} have the same column name{parent}. hash with one namespace "
    "keeps the join after masking; the scan suggested "
)
_TAIL = ". Check the relationship. Change this line if the columns are not related."
_UNIQUE_HEAD = (
    "Likely key: the column name is a key name, and the values look unique in the scanned "
    "rows. hash keeps one output for each key; the scan suggested "
)
_UNIQUE_TAIL = (
    ", which makes different keys equal. Replace with passthrough if the key is not sensitive."
)
# Another column may refer to this key, and a masked key that no longer matches its references
# breaks the join. So unless the strategy is `redact`, the scan only offers `hash`.
_UNIQUE_OFFER = (
    "Likely key: the column name is a key name, and the values look unique in the scanned rows. "
    "Other columns may refer to it, so the scan kept the suggestion below, which can make "
    "different keys equal. To keep the key, use hash in one namespace on this column and on every "
    "column that refers to it."
)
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


@dataclass(frozen=True)
class KeyCall:
    """What the rules say about one column. `namespace` set: write `hash` in it, and the note
    lead is `head + suggested + tail`. `namespace` None: the column is a key `hash` cannot read,
    and `head` is the sentence to add to its note."""

    namespace: str | None
    head: str
    tail: str = ""
    # True: keep the chosen strategy and only add `head` to the note.
    offer: bool = False


@dataclass(frozen=True)
class KeyRules:
    groups: tuple[SharedKey, ...]
    calls: Mapping[tuple[str, str], KeyCall]
    # The scan's one namespace allocator, shared with the groups so no two inferred keys collide.
    _spaces: _Namespaces = field(repr=False, compare=False)
    # Tables whose source and target formats can hold a `hash` token (csv or parquet).
    _eligible: frozenset[str] = field(default=frozenset(), repr=False, compare=False)

    def call(self, table: str, column: str) -> KeyCall | None:
        return self.calls.get((table, column))

    def unique_call(
        self, table: str, stats: Any, strategy: str, provider_config: Mapping[str, Any]
    ) -> KeyCall | None:
        """The call for a key-named column that looks unique, given the strategy chosen so far.

        A strategy that makes keys equal is replaced by `hash` only when it is `redact` and the
        table can hold a `hash` token (csv or parquet). `redact` writes one constant, so no join
        through that key works on main and replacing it cannot break one. Any other such strategy
        (`truncate` can stay distinct) keeps its output, whatever the scan size or format, and
        gets an offer (`offer` true): the note says other columns may refer to the key, and no
        namespace is taken. None when the column is not such a key or `strategy` keeps keys apart.
        A key `hash` cannot read gets a call with no namespace, as a member left out of a group
        does. Reads the stored shape and the profile's uniqueness, never a value.
        """
        if not stats.is_likely_unique or not _unique_named(stats.name):
            return None
        holds_hash = table in self._eligible
        if holds_hash and stats.shape in NOT_HASHABLE_SHAPES:
            return KeyCall(None, _NOT_HASHABLE.format(shared="", shape=stats.shape.value))
        label = distribution_behavior_for(strategy, tuple(provider_config.items()))
        if label not in KEY_DESTROYING:
            return None
        if not (holds_hash and strategy == _REPLACEABLE):
            return KeyCall(None, _UNIQUE_OFFER, offer=True)
        return KeyCall(self._spaces.take(stats.name), _UNIQUE_HEAD, _UNIQUE_TAIL)


def key_rules(
    scan: ScanSet,
    declared: Mapping[tuple[str, str], tuple[str, bool]],
    targets: Mapping[str, Mapping[str, Any]],
) -> KeyRules:
    """The groups of `scan` and the call for each member column.

    `declared` maps the (table, column) slots of declared relationships to their namespace and
    placeholder flag: a name group that holds one slot is dropped, so declared input wins, and
    no inferred group takes a declared namespace. `targets` are the allocated targets: a member
    whose source or target format is not on the allowlist stays out of every group.
    """
    declared_slots = set(declared)
    eligible = {
        t.name
        for t in scan.tables
        if _allowed(t.descriptor.get("format")) and _allowed(targets.get(t.name, {}).get("format"))
    }
    names: dict[str, list[tuple[str, Any]]] = {}
    for scanned in scan.tables:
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
        for table, stats in members:
            if stats.shape in NOT_HASHABLE_SHAPES:
                others = [f"{t}.{c}" for t, c in slots if (t, c) != (table, stats.name)]
                shared = f" shared with {_listed(others)}"
                sentence = _NOT_HASHABLE.format(shared=shared, shape=stats.shape.value)
                calls[(table, stats.name)] = KeyCall(None, sentence)
        usable = [(t, s) for t, s in members if t in eligible and s.shape in ELIGIBLE_SHAPES]
        if (
            len({t for t, _ in usable}) < 2
            or len({s.shape for _, s in usable}) != 1
            or not any(_key_named(s.name) for _, s in usable)
        ):
            continue
        used = [(t, s.name) for t, s in usable]
        namespace = spaces.take(usable[0][1].name)
        groups.append(SharedKey(namespace, tuple(used)))
        head, tail = _claim_parts(used, [t for t, s in usable if s.is_likely_unique])
        call = KeyCall(namespace, head, tail)
        for slot in used:
            calls[slot] = call
    return KeyRules(tuple(groups), MappingProxyType(calls), spaces, frozenset(eligible))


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


def _allowed(fmt: object) -> bool:
    # A malformed format is not a string; config validation reports it, so it is not eligible.
    return isinstance(fmt, str) and fmt in ALLOWED_FORMATS


def _joined(name: str) -> str | None:
    """The name's words joined and lower-cased, or None for a name with a `.` or `/`."""
    if "." in name or "/" in name:
        return None
    return "".join(tokenize_header(name)) or None


def _key_named(name: str) -> bool:
    words = tokenize_header(name)
    return bool(words) and bool(KEY_WORD.fullmatch(words[-1])) and _joined(name) is not None


def _unique_named(name: str) -> bool:
    """A key name for the unique rule: a key-named column, or a bare generic name (`pk`)."""
    joined = _joined(name)
    return _key_named(name) or (joined is not None and GENERIC_NAME.fullmatch(joined) is not None)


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
