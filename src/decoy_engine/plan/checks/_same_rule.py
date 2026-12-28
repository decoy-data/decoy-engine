"""Whether a foreign key child writes the rule of its parent key.

A child holds the values of its parent key, so the rule it declares has to be the parent's
(`_relationship_child_rules.py`). The comparison is on what the config says, with no knowledge of a
strategy: two entries are the same when every setting is, by value and type. A default written on
one side only is a difference, because `from_parent` says the same with less. The namespace is the
one exception: the seed's own resolver reads it, so a namespace that the engine filled in, or that a
relationship or the `namespaces` block gives, counts as what it is.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any, Final

from decoy_engine.contracts.value_keyed import (
    declared_namespace_bindings,
    is_own_scope_default,
    relationship_namespace_bindings,
)

__all__ = ["Namespaces", "same_options", "same_rule"]

Entry = Mapping[str, Any]
Declared = tuple[str, Entry]  # a table name and one of its column entries

# The settings of a rule beside `provider_config`, each with the value an omitted one has. Not a
# rule: `vault`, `dtype` and the casting contract, which say how a column is stored and read.
_SETTINGS: Final[Mapping[str, Any]] = {
    "provider": None,
    "deterministic": False,
    "cardinality_mode": None,
    "scale": None,
    "pool_size": None,
    "allow_collisions": False,
    "backend_type": None,
    "backend_version": None,
}


def _alike(one: Any, other: Any) -> bool:
    """Equal in value and type all the way down: `True`, `1` and `1.0` are three values."""
    if type(one) is not type(other):
        return False
    if isinstance(one, dict):
        return one.keys() == other.keys() and all(_alike(v, other[k]) for k, v in one.items())
    if isinstance(one, list | tuple):
        return len(one) == len(other) and all(map(_alike, one, other))
    return bool(one == other)


def same_options(one: Entry, other: Entry) -> bool:
    """The same strategy with the same options, as written."""
    return one.get("strategy") == other.get("strategy") and _alike(
        one.get("provider_config") or {}, other.get("provider_config") or {}
    )


def _groups(config: Mapping[str, Any]) -> set[tuple[str, frozenset[str]]]:
    """Each `coherent_with` group, by its table and columns. Its columns mask under one namespace."""
    return {
        (table["name"], frozenset((col["name"], *col["coherent_with"])))
        for table in config.get("tables") or ()
        if isinstance(table, Mapping)
        for col in table.get("columns") or ()
        if isinstance(col, Mapping) and col.get("coherent_with")
    }


def _bound(
    found: Iterable[tuple[tuple[str, tuple[str, ...]], str]],
    groups: set[tuple[str, frozenset[str]]],
) -> Iterator[Any]:
    """One registry binding per key, the first claim first. A run looks up the exact key, so one of
    several columns binds none of them alone; the columns of a group have the group's."""
    from decoy_engine.relationships import NamespaceBinding

    seen: set[tuple[str, tuple[str, ...]]] = set()
    for (table, columns), namespace in found:
        grouped = (table, frozenset(columns)) in groups
        keys = [(table, (c,)) for c in columns] if grouped else [(table, columns)]
        new = [key for key in keys if key not in seen]
        seen |= {*new}
        yield NamespaceBinding(namespace, tuple(new))


class Namespaces:
    """The namespace each key column of a config masks under, from the config alone."""

    def __init__(self, config: Mapping[str, Any]) -> None:
        from decoy_engine.relationships import NamespaceRegistry

        declared = list(declared_namespace_bindings(config.get("namespaces")))
        links = list(relationship_namespace_bindings(config.get("relationships")))
        groups = _groups(config)
        self._own = NamespaceRegistry(tuple(_bound(declared, groups)))
        self._all = NamespaceRegistry(tuple(_bound([*declared, *links], groups)))

    @staticmethod
    def _resolve(registry: Any, table: str, entry: Entry) -> str | None:
        from decoy_engine.relationships import seed_namespace

        found = seed_namespace(registry, table, entry)
        bound: str | None = registry.for_column(table, (entry["name"],))
        if bound is None and is_own_scope_default(table, entry):
            return None
        return found or bound

    def agree(self, child: Declared, parent: Declared) -> bool:
        """A child that claims no namespace has its parent's. What its relationship gives it is
        no claim: the relationship gives the parent the same."""
        claim = self._resolve(self._own, *child)
        return claim is None or claim == self._resolve(self._all, *parent)


def same_rule(child: Declared, parent: Declared, namespaces: Namespaces) -> bool:
    """Whether `child` writes the rule of `parent`, under the same namespace."""
    (_, one), (_, other) = child, parent
    return (
        same_options(one, other)
        and all(_alike(one.get(k, v), other.get(k, v)) for k, v in _SETTINGS.items())
        and list(one.get("coherent_with") or ()) == list(other.get("coherent_with") or ())
        and namespaces.agree(child, parent)
    )
