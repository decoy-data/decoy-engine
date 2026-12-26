"""Refuse a job whose dispatch order meets a masked member of a composite key at the wrong time.

A composite child key is written as one unit, and the work order does not place that unit against
the other nodes that touch only some of its columns. A pandas route runs the job only when each
masked member of such a key has the key as its one writer, and every relationship that reads the
member as a parent key runs after it. Otherwise a key can be looked up after part of it has
changed, so good rows become orphans, or a child can take the source value.

Both pandas routes hand the order they will dispatch in to this one function, before a table is
masked. The out-of-core route joins every key against the source and does not need it, so the
refusal is here and not in the plan. A member no rule masks is the same before and after.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._error_base import raise_bare
from decoy_engine.plan._errors import refusal_error

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.work_order.operations import NodeKey, ResolvedOperation
    from decoy_engine.relationships import RelationshipGraph

_Column = tuple[str, str]
_UNMASKED = frozenset({"passthrough", "from_parent"})


def _masked_members(
    members: set[_Column], own_rules: set[_Column], graph: RelationshipGraph
) -> set[_Column]:
    """The members that a masking rule writes, or whose values come from a column one writes."""
    parents: dict[_Column, set[_Column]] = {}
    for edge in graph.edges:
        for parent, child in zip(edge.parent_columns, edge.child_columns, strict=True):
            parents.setdefault((edge.child_table, child), set()).add((edge.parent_table, parent))
    found: set[_Column] = set()
    for member in members:
        sources = {member}
        waiting = [member]
        while waiting:
            new = parents.get(waiting.pop(), set()) - sources
            sources |= new
            waiting += new
        if sources & own_rules:
            found.add(member)
    return found


def refuse_unordered_members(
    dispatch: Sequence[WorkNode], ops: Mapping[NodeKey, ResolvedOperation], graph: RelationshipGraph
) -> None:
    """Raise `relationship_key_order_unsupported`, naming the column, before any masking.

    `dispatch` is every node in the order the route runs them, and `ops` says what each writes. A
    node whose writes cannot be named counts as a writer of every member of its table."""
    position = {node.key: i for i, node in enumerate(dispatch)}
    writers: dict[_Column, set[int]] = {}
    members = {
        (node.table, column)
        for node in dispatch
        if node.kind == "composite_fk_group"
        for column in node.columns
    }
    own_rules: set[_Column] = set()
    for i, node in enumerate(dispatch):
        op = ops[node.key]
        columns = {(node.table, column) for column in op.writes}
        if op.wildcard:
            columns |= {member for member in members if member[0] == node.table}
        for column in columns:
            writers.setdefault(column, set()).add(i)
        if op.kind != "fk" and node.strategy not in _UNMASKED:
            own_rules |= columns
    unordered = {member for member in members if len(writers.get(member, ())) > 1}
    for edge in graph.edges:
        reader = position.get((edge.child_table, edge.child_columns))
        for name in edge.parent_columns:
            member = (edge.parent_table, name)
            if reader is not None and member in members and reader <= max(writers[member]):
                unordered.add(member)
    for table, name in sorted(_masked_members(unordered, own_rules, graph)):
        at = config_root_position("tables", Name(table), "columns", Name(name))
        refusal = config_refusal(at, Problem.NOT_ALLOWED)
        raise_bare(refusal_error(reasons.plan.RELATIONSHIP_KEY_ORDER_UNSUPPORTED, refusal))
