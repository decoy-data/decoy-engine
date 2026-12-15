"""Which masking rules draw by source value: the one resolver of a column's `deterministic` flag.

A value-keyed rule gives equal source values equal fakes from the mask key. This follows the
pattern of Delphix Secure Lookup, which hashes the input with a key to pick from a list and makes
a random pick an explicit setting. The engine has no second rule for it: config validation (which
stamps the answer into the dump) and the pre-validation secret walk both call
`resolve_deterministic`, so a raw config and its validated form cannot disagree about keyed-ness.
This module imports pydantic only.

The default of an omitted flag: a top-level `faker` rule outside a composite group is value-keyed
when its cardinality mode is omitted or `reuse`. The whole-column modes (`unique`,
`match_source_cardinality`, `scale_source_cardinality`) and every other strategy keep the
position draw. A value-keyed rule that names no namespace gets `<table>.<column>` in the dump. That text is a
default and decides nothing: `build_namespace_registry` is the one resolver of the column's
namespace, and it lets any explicit binding outrank the default.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any

from pydantic import TypeAdapter, ValidationError

__all__ = [
    "composite_member_names",
    "declared_namespace_bindings",
    "default_namespace",
    "is_own_scope_default",
    "is_value_keyed_faker",
    "relationship_namespace_bindings",
    "resolve_allow_collisions",
    "resolve_deterministic",
    "stamp_value_keyed_faker",
]

_REUSE_MODES = frozenset({None, "reuse"})

# The config model's own bool rule, so a raw spelling reads as it will after validation.
_CONFIG_BOOL: TypeAdapter[bool] = TypeAdapter(bool)


def _flag(value: Any) -> bool:
    if value is None:
        return False
    try:
        return _CONFIG_BOOL.validate_python(value)
    except ValidationError:
        return bool(value)


def composite_member_names(columns: Iterable[Any]) -> frozenset[str]:
    """Every column of one table that belongs to a `coherent_with` group.

    A column belongs when it names peers or when a peer names it, so a member that lists
    nothing itself is still a member. The registry's composite binding and the default below
    both read membership from here.
    """
    members: set[str] = set()
    for col in columns:
        if not isinstance(col, Mapping):
            continue
        peers = [c for c in (col.get("coherent_with") or []) if isinstance(c, str)]
        if not peers:
            continue
        name = col.get("name")
        if isinstance(name, str):
            members.add(name)
        members |= {*peers}
    return frozenset(members)


def _defaults_to_value_keyed(column: Mapping[str, Any], composite: Collection[str]) -> bool:
    return (
        column.get("strategy") == "faker"
        and column.get("cardinality_mode") in _REUSE_MODES
        and column.get("name") not in composite
    )


def resolve_deterministic(column: Mapping[str, Any], composite: Collection[str] = ()) -> bool:
    """The `deterministic` flag of one top-level mask column, from its raw or validated mapping.

    A written flag reads with the config model's bool rule; a value the schema would refuse
    reads as its truthiness, so a malformed config is never classified as less keyed than it
    looks. An omitted or null flag takes the default: value-keyed for a `faker` rule whose mode
    is omitted or `reuse` and that is outside every composite group (`composite` names the
    group members of the column's table), position-keyed for everything else. `allow_collisions`
    is a separate override and is not folded in here.
    """
    written = column.get("deterministic")
    if written is not None:
        return _flag(written)
    return _defaults_to_value_keyed(column, composite)


def _escape_part(part: str) -> str:
    return part.replace("\\", "\\\\").replace(".", "\\.")


def default_namespace(table: str, column: str) -> str:
    """The namespace of a value-keyed rule that names none: plain text a user can write too.

    `<table>.<column>`, with a dot or backslash inside a name escaped by a backslash, so
    table `sales.eu` with column `name` and table `sales` with column `eu.name` never share a
    namespace and so never share a mapping. A name without either character is unchanged.
    """
    return f"{_escape_part(table)}.{_escape_part(column)}"


def is_value_keyed_faker(column: Mapping[str, Any]) -> bool:
    """Whether a validated `faker` column draws by source value: `deterministic` or `allow_collisions`.

    The one predicate the stamp, the registry's own-scope precedence and its explicit-conflict
    check, and `seed_namespace` share, so none of them can disagree about which columns are keyed.
    """
    return column.get("strategy") == "faker" and (
        _flag(column.get("deterministic")) or resolve_allow_collisions(column)
    )


def is_own_scope_default(table: str, column: Mapping[str, Any]) -> bool:
    """Whether a value-keyed `faker` column of `table` writes its own `<table>.<column>` namespace.

    Validation writes that text into a value-keyed faker that named no namespace, before any
    saved profile is known. A dump cannot tell the stamp from the same text written by hand, and
    the text is plain, so both read as a default. The registry is the only reader: an explicit
    binding outranks a default, and any other written namespace keeps its conflict check.
    """
    name = column.get("name")
    return (
        is_value_keyed_faker(column)
        and isinstance(name, str)
        and column.get("namespace") == default_namespace(table, name)
    )


def declared_namespace_bindings(
    namespaces: Any,
) -> Iterator[tuple[tuple[str, tuple[str, ...]], str]]:
    """`((table, columns), namespace)` for each `table.col` entry of a `namespaces:` block.

    Names are visited in sorted order. A composite entry joins its columns with `__`. The
    registry and the stamp both read the block through here.
    """
    if not isinstance(namespaces, Mapping):
        return
    for name in sorted(namespaces):
        body = namespaces[name]
        if not isinstance(body, Mapping):
            continue
        for entry in body.get("declared_by", []) or []:
            if not isinstance(entry, str) or "." not in entry:
                continue
            table, part = entry.split(".", 1)
            columns = tuple(part.split("__")) if "__" in part else (part,)
            yield (table, columns), name


def relationship_namespace_bindings(
    relationships: Any,
) -> Iterator[tuple[tuple[str, tuple[str, ...]], str]]:
    """`((table, columns), namespace)` for the parent and each child of a namespaced relationship."""
    for rel in relationships or []:
        if not isinstance(rel, Mapping) or rel.get("namespace") is None:
            continue
        ends = [rel.get("parent"), *(rel.get("children") or [])]
        for end in ends:
            if isinstance(end, Mapping) and isinstance(end.get("table"), str):
                yield (end["table"], tuple(end.get("columns") or ())), rel["namespace"]


def resolve_allow_collisions(column: Mapping[str, Any]) -> bool:
    """The `allow_collisions` override of one column, read with the same bool rule."""
    return _flag(column.get("allow_collisions"))


def stamp_value_keyed_faker(tables: Iterable[Any]) -> None:
    """Write the default flag and namespace into the validated column models of `tables`.

    A column that omitted `deterministic` takes `resolve_deterministic`'s answer. A `faker`
    column outside a composite group that is value-keyed (by that default, by a written
    `deterministic: true` or by `allow_collisions`) and names no namespace takes its own scope,
    `<table>.<column>`. The stamp never copies a `namespaces:` or relationship binding: the
    registry resolves those. Columns written with a flag or a namespace keep them, so stamping a
    dump again changes nothing.
    """
    for table in tables:
        composite = composite_member_names(
            [{"name": c.name, "coherent_with": c.coherent_with} for c in table.columns]
        )
        for col in table.columns:
            omitted = "deterministic" not in col.model_fields_set
            if omitted and resolve_deterministic(
                {
                    "name": col.name,
                    "strategy": col.strategy,
                    "cardinality_mode": col.cardinality_mode,
                },
                composite,
            ):
                col.deterministic = True
            if (
                is_value_keyed_faker(
                    {
                        "strategy": col.strategy,
                        "deterministic": col.deterministic,
                        "allow_collisions": col.allow_collisions,
                    }
                )
                and col.namespace is None
                and col.name not in composite
            ):
                col.namespace = default_namespace(table.name, col.name)
