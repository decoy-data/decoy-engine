"""Which rule made the values of a masked column, read from the config alone.

Reversal needs the rule that produced each cell, and that is not always the rule the column
declares. A foreign key child takes the value its parent key column received, and its own strategy
does not run. A `when:` gate leaves some rows as they were. An orphan key follows the relationship's
`orphan_policy`: `preserve` and `warn` keep it, `remap` masks it with the parent column's own rule.
A `joint_mask` group writes columns beside its own.

`value_origin` collects every way a non-null cell of a column can have been made. One `fpe` rule and
nothing else is a proven origin, so the column can be reversed. An `fpe` rule beside anything else is
mixed: a cell does not say which of the two made it, and `cause` names why.

`masked_rows` answers the other question a caller asks of the same walk: whether a cell can still
hold its source value. `unmask` reverses by `of`; the check before a run reads `masked_rows`.
The check after a run reads `of` and `row_rule`, which names what decides the rows left as they were.
`of` also says whether a full-length `hash` alone made the column, the one case where `unmask` reads
a vault without being told that the vault belongs to the file.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import copy
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from decoy_engine.contracts.output_width import hash_width
from decoy_engine.plan.column_access._declarations import (
    column_access,
    has_when,
    provider_is_composite,
)
from decoy_engine.plan.column_access._retention import Kind, removes_kind
from decoy_engine.plan.column_access._writes import leaves_cell
from decoy_engine.transforms.fpe_options import FpeSettings, resolve_fpe_settings

WHEN_GATE: Final = "when_gate"
ORPHAN_POLICY: Final = "orphan_policy"
WRITTEN_BY_JOINT_MASK: Final = "written_by_joint_mask"
WRITTEN_BY_ANOTHER_RULE: Final = "written_by_another_rule"
SEVERAL_PARENT_RULES: Final = "several_parent_rules"
# The order a mixed column's cause is chosen in when more than one applies.
MIXED_CAUSES: Final = (
    WHEN_GATE,
    ORPHAN_POLICY,
    WRITTEN_BY_JOINT_MASK,
    WRITTEN_BY_ANOTHER_RULE,
    SEVERAL_PARENT_RULES,
)

Column = tuple[str, str]
# What can have written a cell. `ValueOrigin.hash_only` holds only when the first is all there is.
_FULL_HASH: Final = "full_hash"
_OTHER_RULE: Final = "other_rule"
_NO_RULE: Final = "no_rule"
_UNKNOWN: Final = "unknown"
# In how many rows a rule replaces the source value.
MaskedRows = Literal["all", "some", "none"]
# `relationships.normalize_orphan_policy_lookup` keys: parent table and columns, child table and
# columns. The value is the policy word.
EdgeKey = tuple[str, tuple[str, ...], str, tuple[str, ...]]


@dataclass(frozen=True)
class FpeRule:
    """The `fpe` rule of one column. Two rules are equal when they encrypt a value alike."""

    identity: tuple[str, str]  # what the tweak names: a join group or the column
    namespace: str | None
    settings: FpeSettings
    column: str = field(compare=False)


@dataclass(frozen=True)
class ValueOrigin:
    """How the non-null cells of one column were made.

    `fpe` is set only when that one rule made all of them. `cause` is set only when an `fpe` rule
    made some and something else may have made the rest. With neither, `kept` says no rule changed
    the column. `null_loses_key` says a null may stand for a key of which only one part was null:
    masking writes a null to every column of such a key. `may_hold_parent_value` marks a foreign
    key the config does not list: the out-of-core join can have written a masked parent value into
    it. `hash_only` says a full-length `hash` wrote the column and nothing else can have written
    or left a cell of it, and `hash_namespaces` are then the namespaces it hashed under: the
    column's own, or for a child key those of the keys above it."""

    fpe: FpeRule | None
    cause: str | None
    kept: bool
    null_loses_key: bool
    may_hold_parent_value: bool
    hash_only: bool
    hash_namespaces: tuple[str, ...] = ()


@dataclass(frozen=True)
class RowRule:
    """What decides which rows of a column are replaced: its own `when:`, or, for a child key,
    the keys above it. Then `above` lists every column up the chain, `gated_above` the first of
    them with a `when:`, and `key_columns` the columns of the keys that write this one."""

    when: str | None = None
    above: tuple[Column, ...] = ()
    gated_above: Column | None = None
    key_columns: tuple[str, ...] = ()


@dataclass
class _Makers:
    """The rules that can have made a column's cells. `raw` is a cell no rule changed, and
    `source` says a cell may still hold its source value: unlike `raw`, it is false for a column
    that another rule overwrites in every row. `writers` names everything that can have written
    or left a cell."""

    fpe: list[FpeRule] = field(default_factory=list)
    one_way: bool = False
    raw: bool = False
    source: bool = False
    writers: set[str] = field(default_factory=set)
    hashed: set[str] = field(default_factory=set)
    causes: set[str] = field(default_factory=set)

    def add(self, other: _Makers) -> None:
        self.fpe += [rule for rule in other.fpe if rule not in self.fpe]
        self.one_way |= other.one_way
        self.raw |= other.raw
        self.source |= other.source
        self.writers |= other.writers
        self.hashed |= other.hashed
        self.causes |= other.causes

    def covers(self, other: _Makers) -> bool:
        return (
            all(rule in self.fpe for rule in other.fpe)
            and self.one_way >= other.one_way
            and self.raw >= other.raw
        )


def copies_into(listed: bool, composite: bool) -> bool:
    """Whether the run copies a parent key into a child key column. A single-column key with no
    entry has no step of its own, so the config proves no write to it."""
    return listed or composite


class ValueOrigins:
    """The value origins of every column of `config`."""

    def __init__(
        self, config: Mapping[str, Any], policies: Mapping[EdgeKey, str], registry: Any
    ) -> None:
        self._registry = registry
        # Set on the walks `masked_rows` makes: the kind asked about, `None` for every kind.
        self._asks: tuple[Kind | None] | None = None
        self._walks: dict[Kind | None, ValueOrigins] = {}
        self._entries: dict[Column, Mapping[str, Any]] = {}
        self._writers: dict[str, list[Mapping[str, Any]]] = {}
        for table in config.get("tables") or []:
            for entry in table.get("columns") or []:
                self._entries[(table.get("name"), entry.get("name"))] = entry
                self._writers.setdefault(table.get("name"), []).append(entry)
        self._settled: dict[Column, _Makers] = {}
        # child column -> (parent column, policy, whether the key has several columns)
        self._parents: dict[Column, list[tuple[Column, str, bool]]] = {}
        self._key_columns: dict[Column, set[str]] = {}
        for (ptable, pcols, ctable, ccols), policy in policies.items():
            for pcol, ccol in zip(pcols, ccols, strict=True):
                column = (ctable, ccol)
                self._key_columns[column] = self._key_columns.get(column, set()) | set(ccols)
                self._parents.setdefault((ctable, ccol), []).append(
                    ((ptable, pcol), policy, len(ccols) > 1)
                )

    @classmethod
    def from_config(cls, config: Mapping[str, Any], registry: Any) -> ValueOrigins:
        """The origins of a config dict, its orphan policies read by the one parser."""
        from decoy_engine.relationships import normalize_orphan_policy_lookup

        lookup = normalize_orphan_policy_lookup(dict(config))
        return cls(config, {key: policy.value for key, policy in lookup.items()}, registry)

    def masked_rows(self, table: str, column: str, kind: Kind | None = None) -> MaskedRows:
        """In which rows the run takes the column's values of `kind` out (`None`: of every kind).
        What nothing proves replaced counts as kept."""
        walk = self._walks.get(kind)
        if walk is None:
            # The same walk, judging each rule by whether it removes this kind. `of` is not
            # touched: a rule that keeps a kind still changed the cell.
            walk = self._walks[kind] = copy(self)
            walk._asks, walk._settled = (kind,), {}
        makers = walk._makers((table, column))
        if not makers.source:
            return "all"
        return "some" if makers.fpe or makers.one_way else "none"

    def of(self, table: str, column: str) -> ValueOrigin:
        makers = self._makers((table, column))
        mixed = bool(makers.fpe) and (len(makers.fpe) > 1 or makers.one_way or makers.raw)
        cause = next((c for c in MIXED_CAUSES if c in makers.causes), SEVERAL_PARENT_RULES)
        return ValueOrigin(
            fpe=makers.fpe[0] if makers.fpe and not mixed else None,
            cause=cause if mixed else None,
            kept=not makers.fpe and not makers.one_way,
            # Only the key that writes this column counts, not a composite key further up.
            null_loses_key=any(composite for _, _, composite in self._steps((table, column))),
            may_hold_parent_value=self._below_a_masked_key((table, column)),
            hash_only=makers.writers == {_FULL_HASH},
            hash_namespaces=tuple(sorted(makers.hashed)),
        )

    def row_rule(self, table: str, column: str) -> RowRule | None:
        """What decides which rows of the column are replaced, or `None` when nothing proves that
        some are left: no `when:` and no key, a rule of another column writes it too, or a
        composite provider, which runs without its `when:`."""
        target = (table, column)
        entry = self._entries.get(target)
        if entry is None or provider_is_composite(entry.get("provider"), self._registry):
            return None
        for other in self._other_writers(target):
            access = column_access(other, self._registry)
            if column in access.writes or access.writes_unknown:
                return None
        if self._steps(target):
            above = self._above(target)
            gated = next((c for c in above if has_when(self._entries.get(c) or {})), None)
            return RowRule(
                above=above,
                gated_above=gated,
                key_columns=tuple(sorted(self._key_columns[target])),
            )
        if has_when(entry) and entry.get("strategy") not in (None, "passthrough"):
            return RowRule(when=str(entry["when"]))
        return None

    def _above(self, column: Column) -> tuple[Column, ...]:
        """Every parent key column above `column`, nearest first."""
        found: list[Column] = []
        waiting = [column]
        for current in waiting:
            for parent, _, _ in self._parents.get(current, ()):
                if parent not in waiting:
                    waiting.append(parent)
                    found.append(parent)
        return tuple(found)

    def _below_a_masked_key(self, column: Column) -> bool:
        """Whether an unlisted foreign key leads up to a key that a rule changed. A
        self-reference is excluded: the out-of-core route, the only writer of an unlisted key,
        refuses it."""
        waiting, seen = [column], set()
        while waiting:
            current = waiting.pop()
            if current in seen or current in self._entries:
                continue
            seen.add(current)
            for parent, _, _ in self._parents.get(current, ()):
                if parent[0] == current[0]:
                    continue
                above = self._makers(parent)
                if above.fpe or above.one_way:
                    return True
                waiting.append(parent)
        return False

    def _makers(self, column: Column) -> _Makers:
        """Settle `column` after every key above it, with no recursion: a chain has any length."""
        waiting = [column]
        open_: set[Column] = set()
        while waiting:
            current = waiting[-1]
            above = [
                p for p, _, _ in self._steps(current) if p not in self._settled and p not in open_
            ]
            if current in self._settled or not above:
                if current not in self._settled:
                    self._settled[current] = self._settle(current)
                open_.discard(waiting.pop())
                continue
            open_.add(current)
            waiting += above
        return self._settled[column]

    def _steps(self, column: Column) -> list[tuple[Column, str, bool]]:
        """The parent keys the run copies into `column` (`copies_into`)."""
        listed = column in self._entries
        return [step for step in self._parents.get(column, ()) if copies_into(listed, step[2])]

    def _settle(self, column: Column) -> _Makers:
        entry = self._entries.get(column)
        parents = self._steps(column)
        found = _Makers()
        for parent, policy, _ in parents:
            above = _Makers()
            # A key that leads back to itself is not settled yet: nothing proves its first value.
            above.add(
                self._settled.get(parent) or _Makers(one_way=True, source=True, writers={_UNKNOWN})
            )
            if policy in ("preserve", "warn"):
                above.raw = above.source = True
                above.writers.add(_NO_RULE)
                above.causes.add(ORPHAN_POLICY)
            elif policy == "remap":
                # The run masks an orphan with the rule the parent column declares, ungated.
                minted = self._declared(self._entries.get(parent))
                above.source |= minted.source
                # `covers` does not tell one one-way rule from another, so this is carried alone.
                above.writers |= minted.writers
                above.hashed |= minted.hashed
                if not above.covers(minted):
                    above.causes.add(ORPHAN_POLICY)
                    above.add(minted)
            found.add(above)
        if not parents:
            found.add(self._declared(entry))
            # The source stays possible where the rule is gated and writes the cell; a composite
            # head runs without its `when:`.
            if entry is not None and has_when(entry) and self._written_only_when(entry):
                found.raw = found.source = True
                found.writers.add(_NO_RULE)
                found.causes.add(WHEN_GATE)
        self._add_other_writers(column, found)
        if not parents and self._overwritten(column):
            found.source = False
        return found

    def _written_only_when(self, entry: Mapping[str, Any]) -> bool:
        return not leaves_cell(entry, self._registry) and not provider_is_composite(
            entry.get("provider"), self._registry
        )

    def _overwritten(self, column: Column) -> bool:
        """Whether a rule of another column is known to write this one in every row. A
        composite runs without its `when:`."""
        return any(
            column[1] in column_access(entry, self._registry).writes
            and (
                not has_when(entry) or provider_is_composite(entry.get("provider"), self._registry)
            )
            for entry in self._other_writers(column)
        )

    def _declared(self, entry: Mapping[str, Any] | None) -> _Makers:
        """What the column's own rule makes, on the rows it runs on."""
        strategy = None if entry is None else entry.get("strategy")
        # The rule `execution` writes by: a composite head is written even when it says passthrough.
        if entry is None or strategy is None or leaves_cell(entry, self._registry):
            return _Makers(raw=True, source=True, writers={_NO_RULE})
        if self._asks is not None and not removes_kind(entry, self._asks[0], self._registry):
            return _Makers(raw=True, source=True, writers={_NO_RULE})
        cfg = entry.get("provider_config") or {}
        composite = provider_is_composite(entry.get("provider"), self._registry)
        if strategy != "fpe" or composite:
            full = strategy == "hash" and not composite and hash_width(cfg) == hash_width({})
            namespace = entry.get("namespace")
            return _Makers(
                one_way=True,
                writers={_FULL_HASH if full else _OTHER_RULE},
                hashed={str(namespace)} if full and namespace else set(),
            )
        name = str(entry.get("name"))
        group = cfg.get("fpe_join_group") or None
        rule = FpeRule(
            identity=("group", group) if group else ("column", name),
            namespace=entry.get("namespace") or None,
            settings=resolve_fpe_settings(cfg),
            column=name,
        )
        return _Makers(fpe=[rule], writers={_OTHER_RULE})

    def _never_runs(self, column: Column, entry: Mapping[str, Any]) -> bool:
        """A child key column's own strategy does not run, so it writes nothing beside the key. A
        composite provider writes its columns as one bundle, so its members are not skipped."""
        if provider_is_composite(entry.get("provider"), self._registry):
            return False
        return column in self._parents or entry.get("strategy") == "from_parent"

    def _other_writers(self, column: Column) -> list[Mapping[str, Any]]:
        """The entries of the table that run and can write beside their own column."""
        return [
            entry
            for entry in self._writers.get(column[0], ())
            if str(entry.get("name")) != column[1]
            and not self._never_runs((column[0], str(entry.get("name"))), entry)
        ]

    def _add_other_writers(self, column: Column, found: _Makers) -> None:
        for entry in self._other_writers(column):
            access = column_access(entry, self._registry)
            if column[1] in access.writes or access.writes_unknown:
                found.one_way = True
                found.writers.add(_OTHER_RULE)
                joint = entry.get("strategy") == "joint_mask"
                found.causes.add(WRITTEN_BY_JOINT_MASK if joint else WRITTEN_BY_ANOTHER_RULE)
