"""What one table's checks leave behind, and the one function that makes it.

Every route judges a table here: over whole tables as the report is put together, or, where a
route holds one source at a time, while that source is alive. The result holds counts, rates and
the table's schema, never a cell, so the report is put together later with no source left."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, NamedTuple

import pyarrow as pa

from decoy_engine.profiling import passes_through
from decoy_engine.verification.postmask._column_facts import ColumnFacts
from decoy_engine.verification.postmask._contracts import form_checked
from decoy_engine.verification.postmask._date_sentinels import declared_sentinels
from decoy_engine.verification.postmask._kept import (
    Kept,
    KeptRows,
    Subset,
    judge_left_rows,
    must_change_columns,
)
from decoy_engine.verification.postmask._stream_input import TableBatches
from decoy_engine.verification.postmask.distribution import (
    DistributionFinding,
    DistributionInput,
    check_distribution,
    distribution_value_columns,
)
from decoy_engine.verification.postmask.residual_pii import configured_columns

Column = tuple[str, str]

# `pass_failed_with` for a mask table that ended with neither facts nor a reason of its own.
NOT_JUDGED = "post_scan_table_not_judged"


@dataclass(frozen=True)
class TableResult:
    """One judged table, made by `complete` or by `failure` and by nothing else, so a half-filled
    result cannot exist: it holds the facts of every output column and the schemas of both sides
    (`source` and `output` cannot be read), or it holds the reason the table was not judged.
    `problem` is why the table's baseline could not be made, which fails the report. `masks` are
    the rows each conditional column leaves, as booleans over the output (no cell), for the model
    passes the report runs last."""

    facts: Mapping[str, ColumnFacts] | None = None
    left: Mapping[Column, Kept] = field(default_factory=dict)
    failed: str | None = None
    source: TableBatches | None = None
    distribution: tuple[DistributionFinding, ...] = ()
    problem: str | None = None
    output: TableBatches | None = None
    masks: Mapping[Column, KeptRows] = field(default_factory=dict)

    def __post_init__(self) -> None:
        whole = self.facts is not None and self.output is not None and self.failed is None
        failure = self.facts is None and self.failed is not None and self.problem is not None
        if whole == failure:
            raise ValueError("a table result is either complete or a named failure")

    @classmethod
    def complete(
        cls,
        facts: Mapping[str, ColumnFacts],
        *,
        output: TableBatches,
        source: TableBatches | None,
        left: Mapping[Column, Kept],
        distribution: tuple[DistributionFinding, ...] = (),
        masks: Mapping[Column, KeptRows] | None = None,
        problem: str | None = None,
    ) -> TableResult:
        return cls(
            facts=facts,
            left=left,
            source=source,
            distribution=distribution,
            problem=problem,
            output=output,
            masks=masks or {},
        )

    @classmethod
    def failure(cls, reason: str) -> TableResult:
        """The table was not judged, for `reason` (a class name or a named problem)."""
        return cls(failed=reason, problem=reason)


class TableFacts(NamedTuple):
    """What `table_facts` found for one table: the facts, or the class name of the error."""

    facts: Mapping[str, ColumnFacts] | None
    left: Mapping[Column, Kept]
    failed: str | None


def with_judged(
    judged: Mapping[str, TableResult],
    sources: dict[str, TableBatches],
    outputs: dict[str, TableBatches],
    kept: Mapping[Column, KeptRows],
) -> tuple[
    dict[str, TableBatches], dict[str, TableBatches], dict[Column, KeptRows], dict[str, str]
]:
    """`sources`, `outputs` and `kept` with what the results hold (the schemas of both sides, the
    rows each conditional column leaves on the output side), and the reason of each table that
    was not judged."""
    sources |= {n: r.source for n, r in judged.items() if r.source is not None}
    outputs |= {n: r.output for n, r in judged.items() if r.output is not None}
    masks = {column: rows for r in judged.values() for column, rows in r.masks.items()}
    return sources, outputs, {**kept, **masks}


def _gone(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
    raise ValueError("post-scan read a source that was already judged")


def without_rows_to_read(source: TableBatches | None) -> TableBatches | None:
    """`source` as its schema and row count alone."""
    if source is None:
        return None
    return replace(source, read=_gone, resident=None, cell_views={}, identity=None)


def table_facts(
    name: str,
    source: TableBatches | None,
    table: TableBatches,
    config: Mapping[str, Any],
    *,
    kept: Mapping[Column, KeptRows],
    subset: Subset,
    scratch: Path,
    memory_limit: str,
    distribution: DistributionInput | None = None,
) -> TableFacts:
    """Facts for every output column of `table` against `source`, or the class name of the error
    that kept them from being computed. Output null counts and moments are tallied only for the
    columns a distribution check reads. A column with rows left on purpose is then judged over
    its other rows (`_kept`), and returned."""
    # The runner's own name, so a caller that fails one check patches it there.
    from decoy_engine.verification.postmask.runner import column_facts

    declared = declared_sentinels(config)
    found: dict[str, dict[str, ColumnFacts]] = {}
    failed: str | None = None
    try:
        found[name] = column_facts(
            source,
            table,
            table.schema.names,
            scratch=scratch,
            memory_limit=memory_limit,
            value_columns=distribution_value_columns(distribution, name),
            identity=table.identity,
            sentinels={c: d for (t, c), d in declared.items() if t == name},
        )
    except Exception as exc:
        if passes_through(exc):
            raise
        failed = type(exc).__name__
    judged, left = judge_left_rows(
        form_checked(found, {name: table}),
        {column: rows for column, rows in kept.items() if column[0] == name},
        subset,
        strict=must_change_columns(configured_columns(config)),
        scratch=scratch,
        memory_limit=memory_limit,
    )
    return TableFacts(judged.get(name), left, failed)


def suite_facts(
    source_tables: Mapping[str, TableBatches],
    output_tables: Mapping[str, TableBatches],
    config: Mapping[str, Any],
    *,
    judged: Mapping[str, TableResult],
    kept: Mapping[Column, KeptRows],
    subset: Subset,
    scratch: Path,
    memory_limit: str,
    distribution: DistributionInput | None = None,
) -> tuple[dict[str, dict[str, ColumnFacts]], dict[str, str], dict[Column, Kept]]:
    """`table_facts` of each output table, a table already judged keeping its result."""
    facts: dict[str, dict[str, ColumnFacts]] = {}
    failed: dict[str, str] = {}
    left: dict[Column, Kept] = {}
    for name, table in output_tables.items():
        result = judged.get(name) or table_facts(
            name,
            source_tables.get(name),
            table,
            config,
            kept=kept,
            subset=subset,
            scratch=scratch,
            memory_limit=memory_limit,
            distribution=distribution,
        )
        if result.facts is not None:
            facts[name] = dict(result.facts)
        if result.failed is not None:
            failed[name] = result.failed
        left.update(result.left)
    # A table judged earlier that ended as a failure has no output to walk above; it still counts.
    failed |= {n: r.failed for n, r in judged.items() if r.failed is not None}
    return facts, failed, left


def distribution_rows(
    plan: DistributionInput | None,
    outputs: Mapping[str, TableBatches],
    facts: Mapping[str, Mapping[str, ColumnFacts]],
    failed: Mapping[str, str],
    judged: Mapping[str, TableResult],
    *,
    scratch: Path,
    memory_limit: str,
    shape: Callable[[Any], Any] = lambda rows: rows,
) -> tuple[DistributionFinding, ...] | None:
    """The distribution rows of the run: those of judged tables as they were made, the rest
    checked now, all passed through `shape`. None where the run asked for no check."""
    made = tuple(row for result in judged.values() for row in result.distribution)
    rest: Collection[str] = [name for name in outputs if name not in judged]
    found = None
    if plan is not None:
        checked = check_distribution(
            plan,
            {name: outputs[name] for name in rest},
            facts,
            failed,
            scratch=scratch,
            memory_limit=memory_limit,
        )
        found = made + tuple(checked)
    rows = found if plan is not None else (made or None)
    return None if rows is None else shape(rows)
