"""Which columns of one table run on the native kernels and which on the pandas oracle.

A table whose columns split into a native set N and a Python set P runs both halves on the same
batch. This module decides the split and nothing else: the lane says which nodes it can run
natively (`native_ok`), the two executors run their halves, and `pipeline._mixed_columns` puts
the output together.

Targets are what a node may replace, from the resolved operation (`work_order.resolve_operations`),
the one write authority the carry and the ordering edges read too. A node whose writes cannot be
named, or a node that is not scalar, sends the whole table to today's route.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineCode,
    RouteDeclineRecord,
    table_decline,
)


@dataclass(frozen=True)
class ColumnPartition:
    """The two halves of one table's work.

    `native` and `python` are work nodes in the oracle's work order. `native_targets` and
    `python_targets` are the columns each half may replace; they never overlap."""

    table: str
    native: tuple[Any, ...]
    python: tuple[Any, ...]
    native_targets: frozenset[str]
    python_targets: frozenset[str]

    @property
    def is_mixed(self) -> bool:
        return bool(self.native) and bool(self.python)


def _targets(ops: Mapping[Any, Any], nodes: Sequence[Any]) -> frozenset[str]:
    out: set[str] = set()
    for node in nodes:
        out |= set(node.columns) | set(ops[node.key].writes)
    return frozenset(out)


def _components(work: Sequence[Any], ops: Mapping[Any, Any]) -> list[set[Any]]:
    """Nodes tied together by a created-column driver edge, a masked sibling read or a shared
    written column. Each set must run in one half."""
    from decoy_engine.execution._runner import column_dependency_edges

    parent: dict[Any, Any] = {n.key: n.key for n in work}

    def find(k: Any) -> Any:
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a: Any, b: Any) -> None:
        parent[find(a)] = find(b)

    writers: dict[str, list[Any]] = {}
    for node in work:
        for col in _targets(ops, [node]):
            writers.setdefault(col, []).append(node.key)
    for keys in writers.values():
        for other in keys[1:]:
            union(keys[0], other)
    for dependent, drivers in column_dependency_edges(list(work)).items():
        for driver in drivers:
            union(dependent, driver)
    for node in work:
        for col in ops[node.key].masked_reads:
            for writer in writers.get(col, ()):
                union(node.key, writer)
    groups: dict[Any, set[Any]] = {}
    for node in work:
        groups.setdefault(find(node.key), set()).add(node.key)
    return list(groups.values())


def group_drivers_into_python(
    partition: ColumnPartition, work: Sequence[Any], ops: Mapping[Any, Any]
) -> ColumnPartition:
    """Move every component that holds a Python node wholly into Python, in work order.

    A created column reads the masked value of its drivers, and two nodes that write one column
    must run in the order the oracle runs them, so each such set runs together on the oracle.
    Both lanes call this one function."""
    python_keys = {n.key for n in partition.python}
    moved: set[Any] = set()
    for component in _components(work, ops):
        if component & python_keys:
            moved |= component
    python = tuple(n for n in work if n.key in moved)
    native = tuple(n for n in work if n.key not in moved)
    return dataclasses.replace(
        partition,
        native=native,
        python=python,
        native_targets=_targets(ops, native),
        python_targets=_targets(ops, python),
    )


def partition_columns(
    plan: Any,
    table: str,
    native_ok: Callable[[Any], bool],
    *,
    registry: Any,
    graph: Any,
) -> ColumnPartition | RouteDeclineRecord:
    """Split the table's nodes into N and P, or return the table-wide decline.

    `native_ok(node)` is the lane's own per-node verdict. A node whose writes cannot be named
    declines the table, and so does any node that is not scalar: both keep today's route. The
    returned halves are disjoint in what they write, and every node is in one of them."""
    from decoy_engine.execution._runner import build_work_list, in_work_order
    from decoy_engine.execution.work_order import resolve_operations

    work = in_work_order(table, [n for n in build_work_list(plan, registry) if n.table == table])
    if any(n.kind != "scalar" for n in work):
        return table_decline(RouteDeclineCode.NON_SCALAR_NODE, table)
    ops = resolve_operations(work, graph)
    if any(op.wildcard or op.reads_unknown for op in ops.values()):
        return table_decline(RouteDeclineCode.OTHER, table)
    seed = ColumnPartition(
        table=table,
        native=(),
        python=tuple(n for n in work if not native_ok(n)),
        native_targets=frozenset(),
        python_targets=frozenset(),
    )
    return group_drivers_into_python(seed, work, ops)


def plan_for_nodes(plan: Any, table: str, nodes: Sequence[Any]) -> Any:
    """`plan` with the table's work trimmed to `nodes`: every other column entry leaves the seed
    envelope, so the adapter's work list holds only those nodes. The job seed, the other tables
    and the relationships are kept."""
    keep = {c for n in nodes for c in n.columns}
    per_table = tuple(
        (
            name,
            dataclasses.replace(
                seed, per_column=tuple((c, s) for c, s in seed.per_column if c in keep)
            ),
        )
        if name == table
        else (name, seed)
        for name, seed in plan.seed_envelope.per_table
    )
    return dataclasses.replace(
        plan, seed_envelope=dataclasses.replace(plan.seed_envelope, per_table=per_table)
    )


__all__ = [
    "ColumnPartition",
    "group_drivers_into_python",
    "partition_columns",
    "plan_for_nodes",
]
