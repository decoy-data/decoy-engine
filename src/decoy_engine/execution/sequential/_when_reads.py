"""What each `when:` gate and source anchor reads, split out of `_runner` for its size cap.

`source_snapshot_columns` is the one answer for which columns are snapshotted pre-mask; the
lossless ingest (`when_read_columns`) and the absent-column check (`gate_reads`) share its parser.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING

from decoy_engine.plan._types import ColumnSeed

if TYPE_CHECKING:
    from decoy_engine.execution.work_order import WorkOrder
    from decoy_engine.execution.work_order.operations import ResolvedOperation
    from decoy_engine.plan._types import Plan


def when_columns_of(whens: Iterable[object]) -> frozenset[str]:
    """The columns the given `when:` predicates read, from `when_column_refs` (the one producer
    of `when:` reads). A non-string or an unparsable predicate reads nothing here: the evaluator
    raises its coded error for it, so there is nothing to snapshot or ingest exactly."""
    from decoy_engine.errors import ValidationError
    from decoy_engine.expressions._when_parser import parse_when_cached, when_column_refs

    cols: set[str] = set()
    for when in whens:
        if not isinstance(when, str):
            continue
        try:
            cols |= {read.column for read in when_column_refs(parse_when_cached(when))}
        except ValidationError:
            continue
    return frozenset(cols)


def gate_reads(op: ResolvedOperation) -> frozenset[str]:
    """The columns the op's `when:` reads, when dispatch evaluates that gate (`op.gated`), else
    none. The one answer for the snapshot set and the absent-column check."""
    seed = op.node.plan_slice
    if not op.gated or not isinstance(seed, ColumnSeed):
        return frozenset()
    return when_columns_of([seed.when])


def when_read_columns(plan: Plan) -> dict[str, frozenset[str]]:
    """Per table, the columns any column's `when:` reads.

    A `when:` selects rows by the ORIGINAL values of these columns, so this one set feeds both
    the lossless integer ingest (`LosslessInts.when_read`) and the pre-mask snapshot
    (`source_snapshot_columns`).
    """
    out: dict[str, frozenset[str]] = {}
    for table, table_seed in plan.seed_envelope.per_table:
        cols = when_columns_of(seed.when for _name, seed in table_seed.per_column)
        if cols:
            out[table] = out.get(table, frozenset()) | cols
    return out


def source_snapshot_columns(order: WorkOrder) -> dict[str, frozenset[str]]:
    """Every column snapshotted pre-mask, from the compiled `order` alone: each operation's
    `source_reads` (the `joint_mask` `key_by` and `date_shift` `group_by` anchors, always) plus
    each column an evaluated `when:` reads (`gate_reads`) that some operation writes. A `when:`
    column no node writes keeps its original value in the live frame, so it costs no copy. Both
    snapshot sites call this once per order.

    What a node writes comes from its resolved operation (`work_order.operations`), the one
    answer dispatch and ordering share: an FK child writes its child key whatever handler it is
    configured with. A node whose writes cannot be named snapshots every column its table's
    `when:` reads.
    """
    out: dict[str, set[str]] = defaultdict(set)
    reads: dict[str, set[str]] = defaultdict(set)
    for op in order.ops.values():
        if op.source_reads:
            out[op.table] |= op.source_reads
        reads[op.table] |= gate_reads(op)
    for op in order.ops.values():
        hit = reads[op.table] if op.wildcard else reads[op.table] & op.writes
        if hit:
            out[op.table] |= hit
    return {t: frozenset(c) for t, c in out.items() if c}
