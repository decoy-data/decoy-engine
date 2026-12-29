"""Namespace registry: resolves columns to their masking namespace.

The registry is the planning-layer data structure that answers "what
namespace does (table, columns) mask under?" for every column that
appears in the config or in a FK relationship. Two columns bound to the
same namespace mask to the same value; columns in different namespaces
mask independently even if the source values overlap.

The central invariant the registry enforces is **same-FK -> same-mask**:
when a FK edge declares a namespace, the child column auto-inherits
that namespace from the parent. Per the S2 spec TODO 2 resolution, an
explicit override of that inheritance is rejected as `namespace_ambiguity`
rather than silently producing post-mask joins that return zero rows.

Source pattern: URN-style registries in language servers (LSP textDocument
URI -> capabilities) and package managers (canonical package name ->
metadata), where a small, immutable lookup table maps a stable identifier
to its resolved scope. Same shape here: (table, columns) tuple ->
namespace string.

This module's `NamespaceBinding` is distinct from
`decoy_engine.plan._types.NamespaceBinding`: the plan-side type carries
the YAML-serializable `seed` field (S3 fills it with HKDF material); the
registry-side type only carries declaration metadata, since seeds live
in the seed envelope, not the registry.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._error_base import raise_bare
from decoy_engine.config import classify_table_kinds
from decoy_engine.contracts.group_options import join_group_options
from decoy_engine.contracts.value_keyed import (
    composite_default_namespace,
    composite_member_names,
    declared_namespace_bindings,
    is_own_scope_default,
    is_value_keyed_faker,
    relationship_namespace_bindings,
    written_namespace_is_claim,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.profile._types import Profile, Relationship


class NamespaceConfigError(PlanCompileError):
    """Raised by `build_namespace_registry` on namespace-resolution failures.

    Subclass of `PlanCompileError` per the S2 spec TODO 5 resolution:
    callers writing `except PlanCompileError` catch every compile-time
    failure including namespace ones, while `isinstance(e, NamespaceConfigError)`
    + `e.code` still discriminate the specific failure.

    Codes emitted by this module:

    - `namespace_ambiguity`: a column is declared in two namespaces, OR
      a child FK column is explicitly bound to a namespace other than its
      parent's inherited namespace. The override path is intentionally
      rejected; see the spec TODO 2 rationale (post-mask joins would
      return zero rows).
    - `namespace_missing`: a column requires a namespace and none can be
      resolved. Two clauses: (a) a deterministic-mode column in the config
      that does not declare a namespace; (b) a FK `Relationship` with
      `namespace=None` where neither parent nor child column declares
      one explicitly and no auto-binding supplies one. An edge between two
      generate tables is exempt: it takes a derived label (see
      `_generate_only_namespace`) because nothing on it is masked.
    """


@dataclass(frozen=True)
class NamespaceBinding:
    """One namespace and the (table, columns) tuples bound to it.

    Composite columns appear as a single entry per binding: e.g.
    `(enrollments, (member_id, plan_id, effective_date))` is one entry,
    not three separate `member_id` / `plan_id` / `effective_date` ones.
    """

    namespace: str
    declared_by: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True)
class NamespaceRegistry:
    """Runtime lookup table for (table, columns) -> namespace.

    Frozen by construction; rebuilt by `build_namespace_registry` on every
    compile. The `bindings` tuple is sorted by namespace name for
    deterministic iteration; query methods do not depend on order.

    QA-8 F2 (2026-06-01): `_index` is a pre-computed reverse dict
    populated by `build_namespace_registry`. Pre-fix `for_column`
    iterated `bindings` and then `declared_by` for each call -- O(B*K)
    per lookup, called once per deterministic column at compile time.
    The pre-computed dict makes every lookup O(1). The bindings tuple
    is still the canonical source of truth for serialization +
    deterministic iteration.
    """

    bindings: tuple[NamespaceBinding, ...]
    # Tables the config marks as generate tables (from `classify_table_kinds`). An edge whose
    # parent and child are both in this set masks nothing, so it needs no namespace.
    generate_tables: frozenset[str] = frozenset()
    # Lazy-default to empty so older callers constructing
    # NamespaceRegistry(bindings=...) without _index still work; the
    # post-init below populates from bindings if _index is empty.
    _index: dict[tuple[str, tuple[str, ...]], str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # QA-8 F2: rebuild the index if the caller did not supply one.
        # Direct construction from tests or legacy callsites that pass
        # only `bindings` gets the same fast lookups without a code
        # change on their side.
        if not self._index:
            built = {
                bound: binding.namespace
                for binding in self.bindings
                for bound in binding.declared_by
            }
            # _index is technically frozen; bypass dataclass setattr
            # the same way the dataclass init does.
            object.__setattr__(self, "_index", built)

    def for_column(self, table: str, columns: tuple[str, ...]) -> str | None:
        """Return the namespace bound to `(table, columns)`, or None if unbound.

        Unbound columns are not an error at the registry layer: the planner
        only flags missing namespaces for columns that *require* one
        (deterministic-mode columns, FK relationships with no resolvable
        binding). Plain columns with no namespace declaration get None
        and stay namespace-less in the plan.
        """
        return self._index.get((table, columns))

    def for_relationship(self, relationship: Relationship) -> str:
        """Resolve the namespace for a FK Relationship; raises if unresolvable.

        Takes the Profile-side `Relationship`, not the graph-side
        `RelationshipEdge` (per S2 spec L1 resolution): callers resolving a
        relationship's namespace haven't built the graph yet (the graph
        consumes the resolved namespace), so the input shape matches what
        callers actually have.
        """
        if relationship.namespace is not None:
            return relationship.namespace
        # Fall back to whatever the parent or child columns are bound to.
        parent_ns = self.for_column(relationship.parent_table, relationship.parent_columns)
        if parent_ns is not None:
            return parent_ns
        child_ns = self.for_column(relationship.child_table, relationship.child_columns)
        if child_ns is not None:
            return child_ns
        if (
            relationship.parent_table in self.generate_tables
            and relationship.child_table in self.generate_tables
        ):
            return _generate_only_namespace(relationship)
        raise NamespaceConfigError(
            code=reasons.config.NAMESPACE_MISSING,
            path=(
                f"relationships[{relationship.parent_table}.{relationship.parent_columns}->"
                f"{relationship.child_table}.{relationship.child_columns}]"
            ),
            message=(
                f"Relationship {relationship.parent_table}.{relationship.parent_columns} -> "
                f"{relationship.child_table}.{relationship.child_columns} has no resolvable "
                "namespace. Declare a namespace on the relationship, on the parent column, "
                "or on the child column."
            ),
        )

    def members(self, namespace: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Enumerate every (table, columns) bound to `namespace`."""
        for binding in self.bindings:
            if binding.namespace == namespace:
                return binding.declared_by
        return ()

    def declared(self) -> frozenset[str]:
        """The set of namespaces this registry knows about."""
        return frozenset(b.namespace for b in self.bindings)


def build_namespace_registry(
    config: dict[str, Any],
    profile: Profile,
) -> NamespaceRegistry:
    """Build a `NamespaceRegistry` from config + profile.

    Walks these sources, and two different explicit ones raise `namespace_ambiguity`:

    1. `config["namespaces"]`: explicit declarations of the form
       `namespace_name: {declared_by: ["table.col", ...]}`. Each entry
       seeds an initial binding.
    1.5. `config["relationships"]`: a namespace written on a relationship binds its parent and
       children, so a config relationship is as explicit as the block.
    2. `profile.relationships`: FK edges that declare a namespace. The
       child FK column auto-inherits the parent's namespace (the central
       same-FK -> same-mask invariant).

    Raises `NamespaceConfigError` with:

    - `code='namespace_ambiguity'` when the same column is declared in
      two namespaces (explicit declaration vs explicit declaration), OR
      when a child FK column is explicitly bound to a namespace other
      than the namespace it auto-inherits from its parent FK.
    - `code='namespace_missing'` when a deterministic-mode column has
      no namespace declaration (`deterministic: true` requires explicit
      namespace per S1 + S5 R6 reshape).

    Pure function: same `(config, profile)` produces an equal registry.
    """
    # Step 1: parse explicit declarations from config.
    # column_owner: (table, columns) -> namespace name (first declarer).
    # Track ambiguity as the same key landing under two namespaces.
    column_owner: dict[tuple[str, tuple[str, ...]], str] = {}
    namespace_to_columns: dict[str, list[tuple[str, tuple[str, ...]]]] = defaultdict(list)

    # Step 1.5 is the same loop: a relationship the config itself binds to a namespace is explicit
    # too. Its endpoints conflict with the block here, and with the profile in step 2. The
    # own-scope text a faker column was stamped with is not read here: it is a default.
    for key, ns_name in (
        *declared_namespace_bindings(config.get("namespaces", {})),
        *relationship_namespace_bindings(config.get("relationships")),
    ):
        _check_namespace_name(ns_name, key[0], key[1])
        existing = column_owner.get(key)
        if existing is not None and existing != ns_name:
            _raise_ambiguity(key[0], key[1], sorted({existing, ns_name}))
        column_owner[key] = ns_name
        if key not in namespace_to_columns[ns_name]:
            namespace_to_columns[ns_name].append(key)

    # Step 2: auto-bind FK child columns into the parent's namespace.
    # Walks `profile.relationships`. When a relationship declares a
    # namespace, both parent and child columns get bound to it. If the
    # child column is already bound to a different namespace, raise
    # `namespace_ambiguity` (the override-rejection rule from TODO 2).
    for rel in profile.relationships:
        if rel.namespace is None:
            continue
        _check_namespace_name(rel.namespace, rel.parent_table, rel.parent_columns)
        # Parent side.
        parent_key = (rel.parent_table, rel.parent_columns)
        existing_parent_ns = column_owner.get(parent_key)
        if existing_parent_ns is not None and existing_parent_ns != rel.namespace:
            _raise_ambiguity(
                rel.parent_table,
                rel.parent_columns,
                sorted({existing_parent_ns, rel.namespace}),
            )
        if existing_parent_ns is None:
            column_owner[parent_key] = rel.namespace
            if parent_key not in namespace_to_columns[rel.namespace]:
                namespace_to_columns[rel.namespace].append(parent_key)
        # Child side.
        child_key = (rel.child_table, rel.child_columns)
        existing_child_ns = column_owner.get(child_key)
        if existing_child_ns is not None and existing_child_ns != rel.namespace:
            _raise_ambiguity(
                rel.child_table,
                rel.child_columns,
                sorted({existing_child_ns, rel.namespace}),
            )
        if existing_child_ns is None:
            column_owner[child_key] = rel.namespace
            if child_key not in namespace_to_columns[rel.namespace]:
                namespace_to_columns[rel.namespace].append(child_key)

    # Step 2.5 (S8): composite auto-binding. A column declaring `coherent_with` forms a composite
    # group; bind the WHOLE (table, sorted(group)) tuple to one namespace. Every explicit claim on
    # the group must agree: a namespace written on any member, and a declared, relationship or
    # profile binding of the same columns in any order (those keep their written order for FK
    # lookup; the group is matched by membership and published under its sorted key). One agreed
    # claim wins over the generated default, so a binding never conflicts with the default. With no
    # claim the group takes the contract's kind scope. Composite columns are tracked so step 3 does
    # not demand a per-column namespace for them (their namespace is the group binding).
    tables_block = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    # A namespace written on a column is refused when empty or blank, on every path: before
    # composite resolution and whatever the column's flags.
    for table_entry in tables_block:
        if not isinstance(table_entry, dict):
            continue
        for col_entry in table_entry.get("columns", []) or []:
            if isinstance(col_entry, dict) and col_entry.get("namespace") is not None:
                _check_namespace_name(
                    col_entry["namespace"],
                    table_entry.get("name", "?"),
                    (col_entry.get("name", "?"),),
                )
    groups, composite_columns = _composite_groups(config)
    for (tbl, grp), group in groups.items():
        claims = {
            *group.explicit,
            *(
                ns
                for (t, cols), ns in column_owner.items()
                if t == tbl and _same_members(cols, grp)
            ),
        }
        if len(claims) > 1:
            _raise_ambiguity(tbl, grp, sorted(claims))
        ns = next(iter(claims)) if claims else _group_default(tbl, grp, group.head)
        _check_namespace_name(ns, tbl, grp)
        column_owner[(tbl, grp)] = ns
        if (tbl, grp) not in namespace_to_columns[ns]:
            namespace_to_columns[ns].append((tbl, grp))

    # Step 3: deterministic-mode columns must have a namespace.
    for table_entry in tables_block:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        for col_entry in table_entry.get("columns", []) or []:
            if not isinstance(col_entry, dict):
                continue
            # R6 reshape (S5): the deterministic-vs-random axis is a first-class
            # `deterministic: bool` per-column field; a value-keyed faker (also
            # `allow_collisions`) shares the namespace requirement. A column whose strategy
            # treats a written namespace as a claim (faker, nested) joins the conflict check
            # whatever its flags, so a block or relationship binding never silently replaces it.
            needs_ns = bool(col_entry.get("deterministic", False)) or is_value_keyed_faker(
                col_entry
            )
            if not needs_ns and not (
                written_namespace_is_claim(col_entry) and col_entry.get("namespace") is not None
            ):
                continue
            col_name = col_entry.get("name", "?")
            if (table_name, col_name) in composite_columns:
                # Composite columns resolve their namespace via the whole-group
                # binding (step 2.5), not a per-column one (S8).
                continue
            key = (table_name, (col_name,))
            explicit_ns = col_entry.get("namespace")
            if explicit_ns:
                # Explicit per-column namespace declaration; treat like a
                # namespaces-block entry. Check for conflict, then register.
                existing = column_owner.get(key)
                if existing is not None and existing != explicit_ns:
                    if is_own_scope_default(table_name, col_entry):
                        # The own-scope default yields to any explicit binding.
                        continue
                    _raise_ambiguity(table_name, (col_name,), sorted({existing, explicit_ns}))
                if existing is None:
                    column_owner[key] = explicit_ns
                    if key not in namespace_to_columns[explicit_ns]:
                        namespace_to_columns[explicit_ns].append(key)
            elif needs_ns and key not in column_owner:
                raise NamespaceConfigError(
                    code=reasons.config.NAMESPACE_MISSING,
                    path=f"tables.{table_name}.columns.{col_name}",
                    message=(
                        f"Column {table_name}.{col_name} declares "
                        "`deterministic: true` but does not declare a namespace. "
                        "Deterministic columns require an explicit namespace to "
                        "guarantee cross-column consistency."
                    ),
                )

    # Build the final binding tuple, sorted by namespace name for
    # deterministic iteration.
    bindings = tuple(
        NamespaceBinding(namespace=ns, declared_by=tuple(namespace_to_columns[ns]))
        for ns in sorted(namespace_to_columns.keys())
    )
    kinds = classify_table_kinds(config)
    return NamespaceRegistry(
        bindings=bindings,
        generate_tables=frozenset(name for name, kind in kinds.items() if kind == "generate"),
    )


def seed_namespace(
    registry: NamespaceRegistry, table: str, col_entry: Mapping[str, Any]
) -> str | None:
    """The namespace a column's `ColumnSeed` carries: the one place a seed reads it.

    A value-keyed faker column that writes its own `<table>.<column>` text holds a default, so it
    takes what the registry resolved for it (a namespaces block, a relationship or a profile
    binding) and keeps the text when nothing else binds it (`None` from the registry, never a
    falsy test, so a returned binding is always used). A nested column does the same, written or not:
    its children inherit the scope. Every other column keeps what it wrote, so a hash or
    format-preserving column seeds from its own entry. A free function: the registry is a
    decorated dataclass, whose method bodies mutmut does not mutate.
    """
    written: str | None = col_entry.get("namespace")
    if is_own_scope_default(table, col_entry) or written_namespace_is_claim(col_entry):
        bound = registry.for_column(table, (col_entry["name"],))
        return written if bound is None else bound
    return written


def child_namespace(own: str | None, column: str | None) -> str | None:
    """The namespace of a nested child: its own, else the one its column's seed carries."""
    return own or column


def _generate_only_namespace(relationship: Relationship) -> str:
    """The private label of an edge between two generate tables, keyed by the parent key.

    Nothing is masked on such an edge, so the label is never registered, bound to a column or
    written to the plan. It follows the composite precedent: `generated/<table>/<columns>`, with
    the columns joined by `__`. Fan-out children of one parent key share it.
    """
    return f"generated/{relationship.parent_table}/{'__'.join(relationship.parent_columns)}"


@dataclass(frozen=True)
class _CompositeGroup:
    """One `coherent_with` group of a table: the namespaces its members write and its head column.

    The head is the first group column in config order that lists the group, the column whose seed
    the runner executes, so its provider and settings decide the group's default scope.
    """

    explicit: tuple[str, ...]
    head: Mapping[str, Any]


def _same_members(columns: tuple[str, ...], group: tuple[str, ...]) -> bool:
    return tuple(sorted(columns)) == group


def _composite_groups(
    config: dict[str, Any],
) -> tuple[dict[tuple[str, tuple[str, ...]], _CompositeGroup], set[tuple[str, str]]]:
    """Each `coherent_with` group by `(table, sorted columns)`, and the columns that belong to one."""
    tables_block = config.get("tables", []) if isinstance(config.get("tables"), list) else []
    composite_columns: set[tuple[str, str]] = set()
    groups: dict[tuple[str, tuple[str, ...]], _CompositeGroup] = {}
    for table_entry in tables_block:
        if not isinstance(table_entry, dict):
            continue
        table_name = table_entry.get("name", "?")
        columns = join_group_options(
            [c for c in (table_entry.get("columns", []) or []) if isinstance(c, dict)]
        )
        composite_columns |= {(table_name, m) for m in composite_member_names(columns)}
        heads: dict[tuple[str, ...], Mapping[str, Any]] = {}
        for col_entry in columns:
            coherent = [c for c in (col_entry.get("coherent_with") or []) if isinstance(c, str)]
            if coherent:
                group = tuple(sorted({col_entry.get("name", "?"), *coherent}))
                heads.setdefault(group, col_entry)
        for group, head in heads.items():
            written = {
                c["namespace"] for c in columns if c.get("name") in group and c.get("namespace")
            }
            groups[(table_name, group)] = _CompositeGroup(tuple(sorted(written)), head)
    return groups, composite_columns


def _group_default(table: str, group: tuple[str, ...], head: Mapping[str, Any]) -> str:
    """The namespace of a group nothing else binds: the contract's kind scope of its composite
    provider. A structural group with no provider (a config-only check) keeps the legacy text."""
    return composite_default_namespace(head) or f"composite/{table}/{'__'.join(group)}"


def composite_bindings(
    config: dict[str, Any],
) -> tuple[dict[tuple[str, tuple[str, ...]], str], set[tuple[str, str]]]:
    """The namespace of each ``coherent_with`` group, and the columns that belong to one.

    A group takes the explicit ``namespace`` written on any member, else the contract's kind
    default (``composite_default_namespace``); two different explicit names raise
    ``namespace_ambiguity``. A declared or relationship binding of the whole tuple is not read
    here: the registry folds those in. The required-setting check asks this whether a column's
    namespace is derived.
    """
    groups, composite_columns = _composite_groups(config)
    bound: dict[tuple[str, tuple[str, ...]], str] = {}
    for (table, group), info in groups.items():
        if len(info.explicit) > 1:
            _raise_ambiguity(table, group, list(info.explicit))
        bound[(table, group)] = (
            info.explicit[0] if info.explicit else _group_default(table, group, info.head)
        )
    return bound, composite_columns


def _check_namespace_name(namespace: str, table: str, columns: tuple[str, ...]) -> None:
    """Refuse an empty or whitespace namespace name: it would bind columns to no real scope."""
    if namespace.strip():
        return
    # A direct caller can bind a relationship with no columns; the refusal then names the table.
    if columns:
        blank = config_refusal(
            config_root_position("tables", Name(table), "columns", Name(columns[0]), "namespace"),
            Problem.EMPTY,
            hint="Give the namespace a non-empty name",
        )
    else:
        blank = config_refusal(
            config_root_position("tables", Name(table), "namespace"),
            Problem.EMPTY,
            hint="Give the namespace a non-empty name",
        )
    raise_bare(refusal_error(reasons.config.NAMESPACE_MISSING, blank))


def _raise_ambiguity(table: str, columns: tuple[str, ...], conflicting: list[str]) -> None:
    raise NamespaceConfigError(
        code=reasons.config.NAMESPACE_AMBIGUITY,
        path=f"namespaces.{{{','.join(conflicting)}}}.declared_by",
        message=(
            f"Column {table}.{columns} is declared in multiple namespaces: "
            f"{conflicting!r}. Each column may belong to exactly one namespace. "
            "If this column inherits a namespace from a FK relationship, drop "
            "the explicit override; same-FK columns must share a namespace."
        ),
    )
