"""Which columns the declared relationships make keys: one walk over every end of every link."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any


def _part(source: Any, name: str) -> Any:
    return source.get(name) if isinstance(source, Mapping) else getattr(source, name, None)


def relationship_ends(links: Iterable[Any]) -> Iterator[tuple[str, str]]:
    """`(table, column)` for every column of every end of every link, in declared order with the
    parent end first. A column that more than one end names is yielded each time. A link and its
    ends may be config mappings or model objects."""
    for link in links:
        for end in (_part(link, "parent"), *(_part(link, "children") or ())):
            if end is None:
                continue
            table = str(_part(end, "table"))
            for column in _part(end, "columns") or ():
                yield table, str(column)
