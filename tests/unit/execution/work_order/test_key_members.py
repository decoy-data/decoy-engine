"""The key member guard reads what each node writes from its resolved operation."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution.work_order.key_members import refuse_unordered_members
from decoy_engine.execution.work_order.operations import OpKind, ResolvedOperation
from decoy_engine.plan import PlanCompileError
from decoy_engine.relationships import OrphanPolicy, RelationshipEdge, RelationshipGraph

EDGE = RelationshipEdge("p", ("org", "id"), "c", ("org", "ref"), "n", OrphanPolicy.PRESERVE)
GRAPH = RelationshipGraph(edges=(EDGE,), ordering=())


def _op(
    table: str, columns: tuple[str, ...], strategy: str, kind: OpKind = "scalar", **extra: Any
) -> ResolvedOperation:
    node_kind = "composite_fk_group" if kind == "fk" else "scalar"
    node = WorkNode(table, columns, node_kind, strategy, None, None)  # type: ignore[arg-type]
    writes = extra.get("writes", frozenset(columns))
    none = frozenset[str]()
    return ResolvedOperation(
        node, kind, writes, extra.get("wildcard", False), False, False,
        none, none, False, False, none,
    )  # fmt: skip


def _judge(other: ResolvedOperation) -> None:
    parents = [_op("p", (c,), "hash") for c in ("org", "id")]
    ops = [*parents, _op("c", ("org", "ref"), "<group>", "fk"), other]
    refuse_unordered_members([op.node for op in ops], {op.key: op for op in ops}, GRAPH)


@pytest.mark.parametrize(
    "other",
    [
        _op("c", ("x",), "custom", wildcard=True),
        _op("c", ("x",), "custom", writes=frozenset({"x", "org"})),
    ],
    ids=["unnamed writes", "a named extra write"],
)
def test_a_second_writer_of_a_member_is_refused(other: ResolvedOperation) -> None:
    with pytest.raises(PlanCompileError) as err:
        _judge(other)
    assert err.value.code == "relationship_key_order_unsupported"


@pytest.mark.parametrize(
    "other",
    [
        _op("c", ("org",), "passthrough", "passthrough", writes=frozenset()),
        _op("c", ("x",), "hash"),
        _op("z", ("org",), "custom", wildcard=True),
    ],
    ids=["passthrough", "another column", "another table"],
)
def test_a_node_that_does_not_write_a_member_is_no_writer(other: ResolvedOperation) -> None:
    _judge(other)
