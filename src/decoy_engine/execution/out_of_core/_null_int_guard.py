"""Out-of-core source guards: integer nulls, and which code_set sources the route may read.

Integer nulls. Same rule and same error as `execution._guards.reject_null_bearing_int`, but the
out-of-core sources are lazy Parquet readers that must not be materialized, so
the null status comes from footer counts (`LazySource.column_null_counts`). A
column whose footer count is unknown (statistics written off, or any nonempty
row group missing them) is counted by streaming only that column until the first
null or EOF: assuming "no nulls" would keep the fail-open bug and rejecting on
unknown statistics would refuse clean jobs, and a bounded prefix would miss a
late null.

code_set sources. Out-of-core keys the corpus pick on the physical Arrow value and the
full-frame oracle keys it on the value pandas rebuilds. An integer column with a null becomes
float64 in pandas, so `1` is keyed `"1.0"` there and `"1"` here. This module does not teach the
kernel pandas' key text. It decides, before execution, which columns the two keys cannot
disagree on, and sends every other column to a route that runs the oracle handler.

Established solutions (plan CODE-SET-NATIVE section 14.3): admit by proven type before a
physical plan is chosen (the analyzer-time check of Spark Catalyst and the DuckDB binder, as the
faker source-type gate in `_compat._faker_conditional_rejection` already does), and prove
null-freedom from Parquet footer counts, scanning one column only where a footer has none.

`code_set_source_admitted` is the one predicate. The chunked gate, the out-of-core gate, the
preflight and the kernel backstop all call it, so no route keeps its own list of types.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_text
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._guards import null_bearing_int_candidates, null_bearing_int_error
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.execution.out_of_core._compat import OutOfCoreRejection
    from decoy_engine.relationships import RelationshipGraph

# Matches the runner's pinned streaming batch size; only bounds the scan's peak memory.
_SCAN_BATCH_ROWS = 65_536
_KEYED_ON_SOURCE = frozenset({"code_set"})


def _lazy_has_null(source: LazySource, column: str, footer: dict[str, int | None]) -> bool:
    known = footer.get(column)
    if known is not None:
        return known > 0
    for batch in source.iter_batches(_SCAN_BATCH_ROWS, columns=[column]):
        if batch.column(0).null_count > 0:
            return True
    return False


def _integer_has_null(
    source: pa.Table | LazySource,
    table: str,
    column: str,
    footers: dict[str, dict[str, int | None]],
    *,
    scan: bool,
) -> bool | None:
    """Whether an integer column holds a null: None when `column` is not an integer column of
    `source`, or when its footer has no count and `scan` is off (the answer is unknown).

    The one place that reads resident counts and footers; both guards below call it.
    """
    schema = source.schema
    if column not in schema.names or not pa.types.is_integer(schema.field(column).type):
        return None
    if not isinstance(source, LazySource):
        return source.column(column).null_count > 0
    if table not in footers:  # read each table's footer once, not per candidate
        footers[table] = source.column_null_counts()
    if footers[table].get(column) is None and not scan:
        return None
    return _lazy_has_null(source, column, footers[table])


def reject_null_bearing_int_ooc(
    work: Iterable[WorkNode],
    sources: Mapping[str, pa.Table | LazySource],
    relationship_graph: RelationshipGraph,
) -> None:
    """Raise `null_bearing_int_unsupported` for a masked integer column that holds a null."""
    footers: dict[str, dict[str, int | None]] = {}
    for node in null_bearing_int_candidates(work, relationship_graph):
        source = sources.get(node.table)
        if source is None:
            continue
        if _integer_has_null(source, node.table, node.columns[0], footers, scan=True):
            raise null_bearing_int_error(node)


def null_free_int_columns(
    work: Iterable[WorkNode],
    sources: Mapping[str, pa.Table | LazySource],
    relationship_graph: RelationshipGraph,
    *,
    scan: bool,
) -> frozenset[tuple[str, str]]:
    """`(table, column)` of each masked code_set integer column proven to hold no null.

    Resident tables answer from the Arrow null count and lazy sources from footer counts. A
    footer with no count is streamed only when `scan` is set (a forced run); otherwise the
    column stays unproven, so an `auto` route never reads data to admit a job.
    """
    footers: dict[str, dict[str, int | None]] = {}
    proven: set[tuple[str, str]] = set()
    # FK children are exempt: resolved by the join, never read by the code_set kernel
    for node in null_bearing_int_candidates(work, relationship_graph, _KEYED_ON_SOURCE):
        source = sources.get(node.table)
        if source is None:
            continue
        column = node.columns[0]
        if _integer_has_null(source, node.table, column, footers, scan=scan) is False:
            proven.add((node.table, column))
    return frozenset(proven)


_INTEGER_UNPROVEN = "an integer column that is not proven null-free"
_INTEGER_WITH_NULLS = "an integer column with nulls"
_UNKNOWN_TYPE = "of unknown type"


@dataclass(frozen=True)
class CodeSetSourceFacts:
    """The data facts the code_set source gate reads beside the schema types.

    `null_free` holds the `(table, column)` pairs whose integer source is proven to hold no
    null. `defer_unknown` says what a column absent from the schema map means: False declines
    it (an `auto` route), True admits it so the preflight, which holds the loaded schema,
    decides (a forced route).
    """

    null_free: frozenset[tuple[str, str]] = frozenset()
    defer_unknown: bool = False


def code_set_source_admitted(arrow_type: pa.DataType, *, null_free: bool) -> bool:
    """True when out-of-core and full-frame key a column of this type to the same text."""
    return bool(
        pa.types.is_string(arrow_type)
        or pa.types.is_large_string(arrow_type)
        or (pa.types.is_integer(arrow_type) and null_free)
    )


def decline_text(table: str, column: str, kind: str) -> str:
    """The gate's message: true wherever it is shown, including on a forced run."""
    return (
        f"code_set column {name_text(column)} in table {name_text(table)} is {kind}; out-of-core reads text and "
        "null-free integer code columns only. An auto run masks it on the sequential or "
        "full-frame route."
    )


def refuse_text(table: str, column: str, kind: str) -> str:
    """The message of a run that is refused before any output is written."""
    return (
        f"code_set column {name_text(column)} in table {name_text(table)} is {kind}; this out-of-core run is refused "
        "before any output is written. Run it in auto mode, or store the column as text."
    )


def _kind(arrow_type: pa.DataType, *, has_nulls: bool) -> str:
    """The words that fill `{kind}`: the Arrow type, or the integer null state."""
    if pa.types.is_integer(arrow_type):
        return _INTEGER_WITH_NULLS if has_nulls else _INTEGER_UNPROVEN
    return str(arrow_type)


def code_set_source_error(
    table: str, column: str | None, arrow_type: pa.DataType, *, has_nulls: bool
) -> ExecutionError:
    """The refusal the kernel backstop raises for a batch the gate should have kept out."""
    return ExecutionError(
        code=reasons.runtime.OUT_OF_CORE_CODE_SET_SOURCE_NOT_TEXT,
        message=refuse_text(table, column or "?", _kind(arrow_type, has_nulls=has_nulls)),
    )


def _unadmitted_kind(
    node: WorkNode,
    relationship_graph: RelationshipGraph,
    source_types: Mapping[tuple[str, str], pa.DataType] | None,
    facts: CodeSetSourceFacts,
) -> str | None:
    """The `{kind}` of a code_set node the route must not read by Arrow value; None admits."""
    from decoy_engine.execution.out_of_core._compat import _group_c_conditional_rejection

    if node.strategy != "code_set" or source_types is None:
        return None  # not code_set, or a report that carries no source facts (plan 14.5)
    if (
        next(null_bearing_int_candidates([node], relationship_graph, _KEYED_ON_SOURCE), None)
        is None
    ):
        return None  # an FK child is resolved by the join; the code_set kernel never reads it
    if _group_c_conditional_rejection(node) is not None:
        return None  # a shape decline names the cause first (plan 14.6)
    column = node.columns[0]
    source_type = source_types.get((node.table, column))
    if source_type is None:
        return None if facts.defer_unknown else _UNKNOWN_TYPE
    null_free = (node.table, column) in facts.null_free
    if code_set_source_admitted(source_type, null_free=null_free):
        return None
    return _kind(source_type, has_nulls=False)


def code_set_source_rejection(
    node: WorkNode,
    relationship_graph: RelationshipGraph,
    source_types: Mapping[tuple[str, str], pa.DataType] | None,
    facts: CodeSetSourceFacts | None = None,
) -> OutOfCoreRejection | None:
    """The gate's decline for a code_set node whose source the route cannot key like the oracle."""
    from decoy_engine.execution.out_of_core._compat import OutOfCoreRejection

    kind = _unadmitted_kind(node, relationship_graph, source_types, facts or CodeSetSourceFacts())
    if kind is None:
        return None
    return OutOfCoreRejection(
        reasons.runtime.OUT_OF_CORE_CODE_SET_SOURCE_NOT_TEXT,
        decline_text(node.table, node.columns[0], kind),
    )


def refuse_unadmitted_code_set_source(
    work: Iterable[WorkNode],
    relationship_graph: RelationshipGraph,
    source_types: Mapping[tuple[str, str], pa.DataType],
    facts: CodeSetSourceFacts,
) -> None:
    """Preflight: raise the refusal for the first code_set column the route cannot read."""
    for node in work:
        kind = _unadmitted_kind(node, relationship_graph, source_types, facts)
        if kind is not None:
            raise ExecutionError(
                code=reasons.runtime.OUT_OF_CORE_CODE_SET_SOURCE_NOT_TEXT,
                message=refuse_text(node.table, node.columns[0], kind),
            )
