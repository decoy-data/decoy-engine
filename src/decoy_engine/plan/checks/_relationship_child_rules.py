"""Plan-time check: a relationship child key column that declares a mask receives one.

A child key column takes the value its parent key column received, and its own strategy does not
run (docs/relationships.md, "What the two key columns declare"). SQL puts the values of a foreign
key on the referenced side in the same way, and masking tools copy the generator of a primary key
to the columns that reference it. So the check compares what the child declares with the rule the
value really comes from.

A value reaches a child in one of two ways, and the two follow different rules. A key the parent
holds takes the parent's output, so the rule is the one at the top of the chain. An orphan under
`remap` goes to the strategy the immediate parent column declares, one batch of orphans at a time
and with no `when`.

- `relationship_child_rule_mismatch`: the child names a masking strategy, and one of those rules
  leaves values as they are in the source, for every row or for some.
- `relationship_orphan_policy_unmasked`: the policy says an orphan key is masked or stops the run,
  and a key a relationship above kept, or one `remap` cannot change, still reaches the child.

Config only: no source is read, and a refusal names tables and columns, never a value.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.plan.column_access import has_when
from decoy_engine.relationships import key_order

__all__ = ["MASKS_EVERY_VALUE", "MAY_KEEP_A_VALUE", "check_relationship_child_rules"]

# By its documented rule, the strategy never writes a non-null cell as it read it.
MASKS_EVERY_VALUE = frozenset(
    {
        "bucket_perturb",
        "categorical",
        "code_set",
        "date_shift",
        "faker",
        "fpe",
        "group_key",
        "grouped_series",
        "hash",
        "redact",
        "tokenize",
        "windowed_date",
    }
)
# The strategy can return a source value: a short text under `truncate`, another row's key under
# `shuffle`, text no detector matched. A strategy in neither set is treated the same way.
MAY_KEEP_A_VALUE = frozenset(
    {
        "bucketize",
        "derived",
        "derived_aggregate",
        "formula",
        "geo_generalize",
        "joint_mask",
        "nested",
        "shuffle",
        "text_mask",
        "text_redact",
        "top_code",
        "truncate",
    }
)
_PASSTHROUGH = "passthrough"
_FROM_PARENT = "from_parent"

Column = tuple[str, str]
KeyColumns = tuple[str, tuple[str, ...]]
Entry = Mapping[str, Any]


@dataclass(frozen=True)
class _Pair:
    """One child key column and the parent key column at the same place of the key."""

    relationship: int
    parent: Column
    child: Column
    policy: Any
    # No order lets the relationship read the parent column masked: a tenant id on both ends of a
    # self-reference, or in two tables that reference each other. The child gets the source value.
    read_unmasked: bool
    composite: bool


def _list(owner: Mapping[str, Any], key: str) -> list[Any]:
    value = owner.get(key)
    return value if isinstance(value, list) else []


def _key(end: Any) -> KeyColumns | None:
    if not isinstance(end, Mapping) or not isinstance(end.get("table"), str):
        return None
    return end["table"], tuple(c for c in _list(end, "columns") if isinstance(c, str))


def _edges(config: Mapping[str, Any]) -> Iterator[tuple[int, Any, KeyColumns, KeyColumns]]:
    """`(relationship position, orphan policy, parent key, child key)` per child, in config order.
    A shape the config model refuses is skipped."""
    for index, rel in enumerate(_list(config, "relationships")):
        if not isinstance(rel, Mapping):
            continue
        parent = _key(rel.get("parent"))
        for end in _list(rel, "children"):
            child = _key(end)
            if parent is not None and child is not None and len(parent[1]) == len(child[1]):
                yield index, rel.get("orphan_policy"), parent, child


def _pairs(config: Mapping[str, Any]) -> list[_Pair]:
    edges = list(_edges(config))
    unordered = key_order((parent, child) for _, _, parent, child in edges).unordered
    pairs: list[_Pair] = []
    for index, policy, parent, child in edges:
        early = {(table, c) for table, columns in unordered[child] for c in columns}
        for p, c in zip(parent[1], child[1], strict=True):
            source = (parent[0], p)
            composite = len(child[1]) > 1
            pairs.append(_Pair(index, source, (child[0], c), policy, source in early, composite))
    return pairs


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


def _same_rule(one: Entry, other: Entry) -> bool:
    """Equal strategy and options, as written."""
    return one.get("strategy") == other.get("strategy") and (one.get("provider_config") or {}) == (
        other.get("provider_config") or {}
    )


def _keeps_values(rule: Entry | None, child: Entry) -> bool:
    """Whether `rule` can leave a source value under a child that declares a mask of its own."""
    if rule is None or not _is_mask(rule):
        return True
    return rule.get("strategy") not in MASKS_EVERY_VALUE and not _same_rule(rule, child)


@dataclass(frozen=True)
class _Keys:
    """The key columns of a config, with the walk from a child up to the rules it follows."""

    entries: Mapping[Column, Entry]
    by_child: Mapping[Column, list[_Pair]]

    def heads(self, above: list[_Pair]) -> Iterator[Entry | None]:
        """The rules at the top of the chain; `None` for a generated or unlisted column.

        An unlisted column in the middle of a chain is written only as a member of a composite
        key. A single-column key has no step of its own then, so its values are the source's."""
        for pair in above:
            entry = self.entries.get(pair.parent)
            written = any(
                entry is not None or p.composite for p in self.by_child.get(pair.parent, ())
            )
            if not written:
                yield entry

    def takes_source_value(self, column: Column, child: Entry) -> bool:
        above = _pairs_above(column, self.by_child)
        if any(p.read_unmasked for p in above):
            return True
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


def _refuse(code: reasons.ReasonCode, position: ConfigPosition) -> PlanCompileError:
    return refusal_error(code, config_refusal(position, Problem.NOT_ALLOWED))


def check_relationship_child_rules(config: dict[str, Any]) -> None:
    """Refuse a child key column that declares a mask and can receive an unmasked key.

    Raises ``PlanCompileError`` on the first such column, then on the first such orphan policy, in
    config order.
    """
    pairs = _pairs(config)
    by_child: dict[Column, list[_Pair]] = {}
    for pair in pairs:
        by_child.setdefault(pair.child, []).append(pair)
    keys = _Keys(_entries(config), by_child)
    for column in by_child:
        entry = keys.entries.get(column)
        if entry is None or not _is_mask(entry) or not keys.takes_source_value(column, entry):
            continue
        table, name = column
        at = config_root_position("tables", Name(table), "columns", Name(name), "strategy")
        raise _refuse(reasons.plan.RELATIONSHIP_CHILD_RULE_MISMATCH, at)
    for pair in pairs:
        if keys.orphans_stay_unmasked(pair):
            at = config_root_position("relationships", pair.relationship, "orphan_policy")
            raise _refuse(reasons.plan.RELATIONSHIP_ORPHAN_POLICY_UNMASKED, at)
