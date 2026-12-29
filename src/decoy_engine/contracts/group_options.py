"""The options of a composite group: an option counts on whichever column of the group it stands.

The columns of a `coherent_with` group are drawn in one pass from the entry of its first column. So
the first column gets the options that the others write, here and nowhere else: the plan seeds, the
default namespace and the provider bindings all read the entries that `join_group_options` returns.
A group that writes one option with two values is refused at validation
(`plan.checks._composite_keep`), which asks `group_option_conflict`.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

__all__ = ["OptionConflict", "group_option_conflict", "join_group_options"]

Entry = Mapping[str, Any]


@dataclass(frozen=True)
class OptionConflict:
    """Two columns of one group that write `option` with different values."""

    first: str
    second: str
    option: Any


def _options(entry: Entry) -> dict[Any, Any]:
    """The options `entry` writes. A null option is one that is not set."""
    config = entry.get("provider_config")
    options = config if isinstance(config, Mapping) else {}
    return {key: value for key, value in options.items() if value is not None}


def _comparable(option: Any, value: Any) -> Any:
    """`value` as it is compared. A bundle is read by column: the order of its items and an empty
    `config` are no difference."""
    if option != "bundle" or not isinstance(value, list):
        return value
    if not all(isinstance(item, Mapping) for item in value):
        return value
    return {
        str(item.get("column")): {k: v for k, v in item.items() if k != "config" or v}
        for item in value
    }


def _groups(columns: Sequence[Entry]) -> Iterator[tuple[int, list[Entry]]]:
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


def join_group_options(columns: Sequence[Entry]) -> list[Entry]:
    """`columns` with the options of each group on its first column. A column whose options do not
    change keeps its own entry, so its plan seed stays the same."""
    joined = list(columns)
    for place, (head, *others) in _groups(columns):
        own = _options(head)
        added = {k: v for entry in reversed(others) for k, v in _options(entry).items()}
        added = {k: v for k, v in added.items() if k not in own}
        if added:
            joined[place] = {**head, "provider_config": {**own, **added}}
    return joined


def group_option_conflict(columns: Sequence[Entry]) -> OptionConflict | None:
    """The first option that two columns of one group write with different values."""
    for _, members in _groups(columns):
        written: dict[Any, tuple[Entry, Any]] = {}
        for entry in members:
            for option, value in _options(entry).items():
                first, wanted = written.setdefault(option, (entry, value))
                if _comparable(option, value) != _comparable(option, wanted):
                    return OptionConflict(first["name"], entry["name"], option)
    return None
