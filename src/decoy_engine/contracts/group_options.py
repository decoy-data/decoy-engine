"""The options of a composite group: an option counts on whichever column of the group it stands.

The columns of a `coherent_with` group are drawn in one pass from the entry of its first column. So
the first column gets the options that the others write, here and nowhere else: the plan seeds, the
default namespace and the provider bindings all read the entries that `join_group_options` returns.
A check that judges one member asks `effective_entries`, where each member has the options of its
group. A group that writes one option with two values is refused at validation
(`plan.checks._composite_keep`), which asks `group_option_conflict`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = [
    "OptionConflict",
    "effective_entries",
    "group_option_conflict",
    "join_group_options",
    "same_value",
]

_Entry = Mapping[str, Any]


@dataclass(frozen=True)
class OptionConflict:
    """Two columns of one group that write `option` with different values."""

    first: str
    second: str
    option: Any


def _options(entry: _Entry) -> dict[Any, Any]:
    """The options `entry` writes. A null option is one that is not set."""
    config = entry.get("provider_config")
    options = config if isinstance(config, Mapping) else {}
    return {key: value for key, value in options.items() if value is not None}


def same_value(one: Any, other: Any) -> bool:
    """Equal in value and type all the way down: `True`, `1` and `1.0` are three values. A list and a
    tuple of the same items in the same order are one."""
    if isinstance(one, list | tuple) and isinstance(other, list | tuple):
        return len(one) == len(other) and all(map(same_value, one, other))
    if type(one) is not type(other):
        return False
    if isinstance(one, dict):
        return one.keys() == other.keys() and all(same_value(v, other[k]) for k, v in one.items())
    return bool(one == other)


def _comparable(option: Any, value: Any) -> Any:
    """`value` as two columns compare it. Two bundles are compared by column: the order of the items
    and an empty `config` are no contradiction. The order does count in the one that is drawn."""
    if option != "bundle" or not isinstance(value, list | tuple):
        return value
    if not all(isinstance(item, Mapping) for item in value):
        return value
    return {
        str(item.get("column")): {k: v for k, v in item.items() if k != "config" or v}
        for item in value
    }


def _groups(columns: Sequence[_Entry]) -> Iterator[tuple[int, list[_Entry]]]:
    """The place of each group's first column, and the columns of the group, that one first."""
    seen: set[frozenset[str]] = set()
    for place, head in enumerate(columns):
        peers = [name for name in head.get("coherent_with") or () if isinstance(name, str)]
        if not peers or not isinstance(head.get("name"), str):
            continue
        group = frozenset({head["name"], *peers})
        if group in seen:
            continue
        seen.add(group)
        yield (
            place,
            [
                head,
                *(
                    entry
                    for entry in columns
                    if entry is not head
                    and entry.get("name") in group
                    and entry.get("provider") == head.get("provider")
                ),
            ],
        )


def _joined(members: Sequence[_Entry]) -> dict[Any, Any]:
    """The options that the columns of one group write. The first column that writes one gives it."""
    return {k: v for entry in reversed(members) for k, v in _options(entry).items()}


def join_group_options(columns: Sequence[_Entry]) -> list[_Entry]:
    """`columns` with the options of each group on its first column. A column whose options do not
    change keeps its own entry, so its plan seed stays the same."""
    entries = list(columns)
    for place, members in _groups(columns):
        joined = _joined(members)
        if joined.keys() != _options(members[0]).keys():
            entries[place] = {**members[0], "provider_config": joined}
    return entries


def effective_entries(columns: Sequence[_Entry]) -> list[_Entry]:
    """`columns` with the options of its group on every member, for a check that reads one member."""
    joined: dict[Any, dict[Any, Any]] = {}
    for _, members in _groups(columns):
        options = _joined(members)
        for entry in members:
            joined.setdefault(entry["name"], options)
    return [
        {**entry, "provider_config": joined[entry["name"]]}
        if entry.get("name") in joined
        else entry
        for entry in columns
    ]


def group_option_conflict(columns: Sequence[_Entry]) -> OptionConflict | None:
    """The first option that two columns of one group write with different values."""
    for _, members in _groups(columns):
        written: dict[Any, tuple[_Entry, Any]] = {}
        for entry in members:
            for option, value in _options(entry).items():
                first, wanted = written.setdefault(option, (entry, value))
                if not same_value(_comparable(option, value), _comparable(option, wanted)):
                    return OptionConflict(first["name"], entry["name"], option)
    return None
