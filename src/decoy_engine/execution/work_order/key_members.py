"""Refuse a job whose dispatch order meets a masked member of a composite key at the wrong time.

A composite child key is written as one unit, and the work order does not place that unit against
a relationship that has only some of its columns. A pandas route can then go wrong in two ways:

- two composite child keys of one table share a member, so the second looks its rows up after the
  first has masked part of their key, and good rows become orphans;
- a relationship reads the member as a parent key before the unit is written, so its child gets
  the source value.

Both pandas routes hand the order they will dispatch in to this one function, before a table is
masked. The out-of-core route joins every key against the source and does not need it, so the
refusal is here and not in the plan. A member no rule masks is the same before and after.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from decoy_engine import reasons
from decoy_engine._config_text import Name, Problem, config_refusal, config_root_position
from decoy_engine._error_base import raise_bare
from decoy_engine.plan._errors import refusal_error

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.relationships import RelationshipGraph

_Column = tuple[str, str]
_UNMASKED = frozenset({"passthrough", "from_parent"})


def _masked_members(
    members: set[_Column], dispatch: Sequence[WorkNode], graph: RelationshipGraph
) -> set[_Column]:
    """The members whose values come from a column that a masking rule writes."""
    from decoy_engine.execution._runner import _writer_output_columns

    masked = {
        (node.table, column)
        for node in dispatch
        if node.kind != "composite_fk_group" and node.strategy not in _UNMASKED
        for column in _writer_output_columns(node)
    }
    parents: dict[_Column, set[_Column]] = {}
    for edge in graph.edges:
        for parent, child in zip(edge.parent_columns, edge.child_columns, strict=True):
            parents.setdefault((edge.child_table, child), set()).add((edge.parent_table, parent))
    found: set[_Column] = set()
    for member in members:
        above: set[_Column] = set()
        waiting = [member]
        while waiting:
            new = parents.get(waiting.pop(), set()) - above
            above |= new
            waiting += new
        if above & masked:
            found.add(member)
    return found


def refuse_unordered_members(dispatch: Sequence[WorkNode], graph: RelationshipGraph) -> None:
    """Raise `relationship_key_order_unsupported`, naming the column, before any masking.

    `dispatch` is every node in the order the route runs them."""
    writers: dict[_Column, list[int]] = {}
    position = {node.key: i for i, node in enumerate(dispatch)}
    for i, node in enumerate(dispatch):
        if node.kind == "composite_fk_group":
            for column in node.columns:
                writers.setdefault((node.table, column), []).append(i)
    unordered = {member for member, at in writers.items() if len(at) > 1}
    for edge in graph.edges:
        reader = position.get((edge.child_table, edge.child_columns))
        for column in edge.parent_columns:
            member = (edge.parent_table, column)
            if reader is not None and any(reader <= at for at in writers.get(member, ())):
                unordered.add(member)
    for table, column in sorted(_masked_members(unordered, dispatch, graph)):
        at = config_root_position("tables", Name(table), "columns", Name(column))
        refusal = config_refusal(at, Problem.NOT_ALLOWED)
        raise_bare(refusal_error(reasons.plan.RELATIONSHIP_KEY_ORDER_UNSUPPORTED, refusal))
