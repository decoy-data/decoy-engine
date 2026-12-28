"""Plan-time check: a relationship child key column declares what it receives.

A child key column takes the value its parent key column received, and its own strategy does not
run (docs/relationships.md, "What the two key columns declare"). SQL puts the values of a foreign
key on the referenced side in the same way, and masking tools copy the generator of a primary key
to the columns that reference it. So the check compares what the child declares with the rule the
value really comes from.

A value reaches a child in one of two ways. A key the parent
holds takes the parent's output, so the rule is the one at the top of the chain. An orphan under
`remap` goes to the strategy the immediate parent column declares, one batch of orphans at a time
and with no `when`. A key with several parents takes the rule of the first (`edge_order`).

- `relationship_child_rule_mismatch`: the child names a masking strategy, and one of those rules
  leaves values as they are in the source, for every row or for some.
- `relationship_child_rule_differs`: the parent key is masked, and the child declares something
  else: another rule, `passthrough`, or a `when` of its own.
- `relationship_key_order_unsupported`: a relationship reads a masked member of a composite child
  key, and the run does not order the two.
- `relationship_orphan_policy_unmasked`: the policy says an orphan key is masked or stops the run,
  and a key a relationship above kept, or one `remap` cannot change, still reaches the child. The
  same reason covers a masked member of a composite key that two relationships write under
  policies that disagree.

Config only: no source is read, and a refusal names tables and columns, never a value.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    Name,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
)
from decoy_engine._safe_text import SafeText
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._same_rule import Namespaces, same_options, same_rule
from decoy_engine.plan.column_access import MASKS_EVERY_VALUE, MAY_KEEP_A_VALUE, has_when

__all__ = [
    "MASKS_EVERY_VALUE",
    "MAY_KEEP_A_VALUE",
    "check_relationship_child_rules",
    "key_columns_that_can_keep_a_value",
]

# `from_parent` is no fix for this key: a run needs its rule for the orphans of the table below.
_MIDDLE_KEY_WHEN = SafeText.const(
    "A foreign key column has a when, but its values come from its parent key in every row. Its rule "
    "masks the orphans of the table below. Keep the rule and remove the when."
)
_PASSTHROUGH = "passthrough"
_FROM_PARENT = "from_parent"

Column = tuple[str, str]
KeyColumns = tuple[str, tuple[str, ...]]
Entry = Mapping[str, Any]


@dataclass(frozen=True)
class _Edge:
    """One relationship child, with its key columns as declared."""

    relationship: int
    policy: Any
    parent: KeyColumns
    child: KeyColumns


@dataclass(frozen=True)
class _Pair:
    """One child key column and the parent key column at the same place of the key."""

    relationship: int
    parent: Column
    child: Column
    policy: Any
    composite: bool
    masks_orphans: bool  # `remap`, and the parent whose rule the orphans of the child key take


def _list(owner: Mapping[str, Any], key: str) -> list[Any]:
    value = owner.get(key)
    return value if isinstance(value, list) else []


def _key(end: Any) -> KeyColumns | None:
    if not isinstance(end, Mapping) or not isinstance(end.get("table"), str):
        return None
    return end["table"], tuple(c for c in _list(end, "columns") if isinstance(c, str))


def _edges(config: Mapping[str, Any]) -> Iterator[_Edge]:
    """Every relationship child in config order. A shape the config model refuses is skipped."""
    for index, rel in enumerate(_list(config, "relationships")):
        if not isinstance(rel, Mapping):
            continue
        parent = _key(rel.get("parent"))
        for end in _list(rel, "children"):
            child = _key(end)
            if parent is not None and child is not None and len(parent[1]) == len(child[1]):
                yield _Edge(index, rel.get("orphan_policy"), parent, child)


def _pairs(edges: list[_Edge]) -> list[_Pair]:
    from decoy_engine.relationships import edge_order

    first: dict[KeyColumns, KeyColumns] = {}
    for e in sorted(edges, key=lambda e: edge_order(e.parent, e.child)):
        first.setdefault(e.child, e.parent)
    return [
        _Pair(
            relationship=e.relationship,
            parent=(e.parent[0], p),
            child=(e.child[0], c),
            policy=e.policy,
            composite=len(e.child[1]) > 1,
            masks_orphans=e.policy == "remap" and first[e.child] == e.parent,
        )
        for e in edges
        for p, c in zip(e.parent[1], e.child[1], strict=True)
    ]


def _entries(config: Mapping[str, Any]) -> dict[Column, Entry]:
    return {
        (table["name"], col["name"]): col
        for table in _list(config, "tables")
        if isinstance(table, Mapping) and isinstance(table.get("name"), str)
        for col in _list(table, "columns")
        if isinstance(col, Mapping) and isinstance(col.get("name"), str)
    }


def _pairs_above(column: Column, by_child: Mapping[Column, list[_Pair]]) -> list[_Pair]:
    """Every pair between `column` and the columns its values start from. A cycle ends the walk;
    the graph check refuses it."""
    found: list[_Pair] = []
    waiting, seen = [column], {column}
    while waiting:
        for pair in by_child.get(waiting.pop(), ()):
            found.append(pair)
            if pair.parent not in seen:
                seen.add(pair.parent)
                waiting.append(pair.parent)
    return found


def _is_mask(entry: Entry | None) -> bool:
    return entry is not None and entry.get("strategy") not in (_PASSTHROUGH, _FROM_PARENT)


def _keeps_values(rule: Entry | None, child: Entry) -> bool:
    """Whether `rule` can leave a source value under a child that declares a mask of its own."""
    if rule is None or not _is_mask(rule):
        return True
    return rule.get("strategy") not in MASKS_EVERY_VALUE and not same_options(rule, child)


@dataclass(frozen=True)
class _Keys:
    """The key columns of a config, with the walk from a child up to the rules it follows."""

    entries: Mapping[Column, Entry]
    by_child: Mapping[Column, list[_Pair]]

    def tops(self, above: list[_Pair]) -> Iterator[tuple[_Pair, Entry | None]]:
        """The rules at the top of the chain, each with the pair that reads it; `None` for a
        generated or unlisted column.

        An unlisted column in the middle of a chain is written only as a member of a composite
        key. A single-column key has no step of its own then, so its values are the source's."""
        for pair in above:
            entry = self.entries.get(pair.parent)
            written = any(
                entry is not None or p.composite for p in self.by_child.get(pair.parent, ())
            )
            if not written:
                yield pair, entry

    def heads(self, above: list[_Pair]) -> Iterator[Entry | None]:
        return (rule for _, rule in self.tops(above))

    def masked(self, column: Column) -> bool:
        """Whether a masking rule writes the column or one its values come from."""
        above = _pairs_above(column, self.by_child)
        return any(_is_mask(self.entries.get(c)) for c in (column, *(p.parent for p in above)))

    def takes_source_value(self, column: Column, child: Entry) -> bool:
        above = _pairs_above(column, self.by_child)
        if any(
            _keeps_values(h, child) or (h is not None and has_when(h)) for h in self.heads(above)
        ):
            return True
        minted = (self.entries.get(p.parent) for p in above if p.policy == "remap")
        return any(
            _keeps_values(m, child)
            for m in minted
            if m is not None and m.get("strategy") != _FROM_PARENT
        )

    def rules_of(self, column: Column) -> Iterator[tuple[Column, Entry]]:
        """Every masking rule the values of a child key come from: the one at the top of each
        chain, and the one each `remap` on the way masks its orphans with."""
        above = _pairs_above(column, self.by_child)
        sources = [(pair.parent, rule) for pair, rule in self.tops(above)]
        sources += [(p.parent, self.entries.get(p.parent)) for p in above if p.masks_orphans]
        yield from ((source, rule) for source, rule in sources if rule and _is_mask(rule))

    def contradicts_a_parent(self, column: Column, child: Entry, namespaces: Namespaces) -> bool:
        """Whether `child` declares something else than a masking rule its values come from.

        A `when` of its own has no effect, so it is judged first. The rule of a key that masks the
        orphans of a table below has one, so that rule may differ."""
        rules = list(self.rules_of(column))
        if rules and has_when(child):
            return True
        if child.get("strategy") == _FROM_PARENT:
            return False
        if _is_mask(child) and self.masks_orphans_below(column):
            return False
        return any(
            not same_rule((column[0], child), (source[0], rule), namespaces)
            for source, rule in rules
        )

    def masks_orphans_below(self, column: Column) -> bool:
        """Whether a `remap` relationship masks its orphans with the rule `column` declares."""
        return any(
            pair.parent == column and pair.masks_orphans
            for pairs in self.by_child.values()
            for pair in pairs
        )

    def promises_a_mask(self, pair: _Pair, above: list[_Pair]) -> bool:
        entry = self.entries.get(pair.child)
        if _is_mask(entry):
            return True
        follows = entry is not None and entry.get("strategy") == _FROM_PARENT
        return follows and pair.policy == "remap" and any(_is_mask(h) for h in self.heads(above))

    def orphans_stay_unmasked(self, pair: _Pair) -> bool:
        if pair.policy not in ("remap", "fail"):
            return False
        if not self.promises_a_mask(pair, _pairs_above(pair.child, self.by_child)):
            return False
        return self.mints_unmasked(pair) or any(
            p.policy in ("preserve", "warn") or self.mints_unmasked(p)
            for p in _pairs_above(pair.parent, self.by_child)
        )

    def mints_unmasked(self, pair: _Pair) -> bool:
        """Whether `remap` can hand an orphan back as it was: one key shuffled alone stays put."""
        parent = self.entries.get(pair.parent)
        return (
            pair.policy == "remap"
            and parent is not None
            and parent.get("strategy") in ("shuffle", _PASSTHROUGH)
        )


def _tables_below(edges: list[_Edge]) -> dict[str, set[str]]:
    """For each parent table, every table its keys reach."""
    below: dict[str, set[str]] = {}
    for edge in edges:
        below.setdefault(edge.parent[0], set()).add(edge.child[0])
    for reached in below.values():
        waiting = list(reached)
        while waiting:
            new = below.get(waiting.pop(), set()) - reached
            reached |= new
            waiting += new
    return below


def _unordered(edges: list[_Edge], keys: _Keys) -> set[int]:
    """The relationships that can read a member of a composite child key before it is masked.

    A composite child key is written as one unit, and a run does not order that unit against a
    relationship that reads only some of its columns. That matters when the reader's child is in
    the same table, or in a table that leads back to it.

    A child in a later table is left to the route: the sequential route finishes a table before the
    next one, and the full-frame route refuses the job when its order reads the member too early
    (`execution/work_order/key_members.py`). A parent key that is the whole composite key is safe,
    because the relationship graph orders it. So is a member no rule masks.
    """
    below = _tables_below(edges)
    written = dict.fromkeys(e.child for e in edges if len(e.child[1]) > 1)

    found: set[int] = set()
    for edge in edges:
        table, columns = edge.parent
        if edge.child[0] != table and table not in below.get(edge.child[0], ()):
            continue
        for key in written:
            if key[0] == table and key != edge.parent:
                if any(c in key[1] and keys.masked((table, c)) for c in columns):
                    found.add(edge.relationship)
    return found


def _mixed_policies(edges: list[_Edge], keys: _Keys) -> set[int]:
    """The relationships that write a masked member of a composite child key under a policy that
    disagrees with an earlier one on whether an orphan key is kept. The cell can hold one of the
    two values only."""
    members = {(e.child[0], c) for e in edges if len(e.child[1]) > 1 for c in e.child[1]}
    policies: dict[Column, set[bool]] = {}
    found: set[int] = set()
    for edge in edges:
        if edge.policy not in ("preserve", "warn", "remap", "fail"):
            continue
        kept = edge.policy in ("preserve", "warn")
        for name in edge.child[1]:
            column = (edge.child[0], name)
            seen = policies.setdefault(column, set())
            seen.add(kept)
            if column in members and (not kept) in seen and keys.masked(column):
                found.add(edge.relationship)
    return found


def _keys(config: Mapping[str, Any], pairs: list[_Pair]) -> _Keys:
    by_child: dict[Column, list[_Pair]] = {}
    for pair in pairs:
        by_child.setdefault(pair.child, []).append(pair)
    return _Keys(_entries(config), by_child)


def key_columns_that_can_keep_a_value(config: Mapping[str, Any], rule: Entry) -> set[Column]:
    """The child key columns that would be refused with `rule` as their own declaration.

    The `joint_mask` group check asks this for the other columns a group lists, so the two checks
    give one answer about a key column."""
    keys = _keys(config, _pairs(list(_edges(config))))
    return {column for column in keys.by_child if keys.takes_source_value(column, rule)}


def _at_child(column: Column) -> Refusal:
    table, name = column
    at_child = config_root_position("tables", Name(table), "columns", Name(name), "strategy")
    return config_refusal(at_child, Problem.NOT_ALLOWED)


def check_relationship_child_rules(config: dict[str, Any]) -> None:
    """Refuse a child key column that does not declare what it receives.

    Raises ``PlanCompileError`` on the first column that declares a mask and can receive an
    unmasked key, then on the first relationship whose keys the run cannot order, then on the first
    orphan policy that keeps a key it says it masks, then on the first column whose rule differs
    from a masking rule its values come from, each in config order.
    """
    edges = list(_edges(config))
    pairs = _pairs(edges)
    keys = _keys(config, pairs)
    for column in keys.by_child:
        entry = keys.entries.get(column)
        if entry is None or not _is_mask(entry) or not keys.takes_source_value(column, entry):
            continue
        raise refusal_error(reasons.plan.RELATIONSHIP_CHILD_RULE_MISMATCH, _at_child(column))
    declared = _list(config, "relationships")
    unordered = _unordered(edges, keys)
    for index, _rel in enumerate(declared):
        if index in unordered:
            at_relationship = config_root_position("relationships", index)
            refusal = config_refusal(at_relationship, Problem.NOT_ALLOWED)
            raise refusal_error(reasons.plan.RELATIONSHIP_KEY_ORDER_UNSUPPORTED, refusal)
    unmasked = {p.relationship for p in pairs if keys.orphans_stay_unmasked(p)}
    unmasked |= _mixed_policies(edges, keys)
    for index, _rel in enumerate(declared):
        if index in unmasked:
            at_policy = config_root_position("relationships", index, "orphan_policy")
            refusal = config_refusal(at_policy, Problem.NOT_ALLOWED)
            raise refusal_error(reasons.plan.RELATIONSHIP_ORPHAN_POLICY_UNMASKED, refusal)
    namespaces = Namespaces(config) if keys.by_child else None
    for column in keys.by_child:
        entry = keys.entries.get(column)
        if entry and namespaces and keys.contradicts_a_parent(column, entry, namespaces):
            middle = _is_mask(entry) and keys.masks_orphans_below(column)
            raise refusal_error(
                reasons.plan.RELATIONSHIP_CHILD_RULE_DIFFERS,
                _at_child(column),
                text=_MIDDLE_KEY_WHEN if middle else None,
            )
