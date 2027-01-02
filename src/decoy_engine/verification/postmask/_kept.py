"""Rows a config leaves as they were on purpose, and how the post-scan judges them.

A `when:` condition leaves the rows outside it, and a child key whose whole chain keeps every row
is left whole. The caller says which rows those are (`KeptRows`). The detectors and the source
comparison of a column then read only the other rows, under the same rules as a column with no
such rows. The left rows are reported as a warning with their number, never compared and never
silent. Distinct counts stay those of the whole column, so the constant-source exemption does not
widen.

One rule is stricter for a column with its own `when:`. Where the column's rule cannot return a
detected cell unchanged by right (`must_change`), one replaced row that still equals its source
and is detected fails, with no rate threshold.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine._execution_error import postmask_not_inspectable
from decoy_engine.detection.detectors import counting_scope, iter_spans, run_all_detectors
from decoy_engine.internal.cell_identity import cells_same, read_cells
from decoy_engine.internal.cell_text import column_text
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.plan.column_access import MustChange, must_change
from decoy_engine.profiling import KEY_BATCH_ROWS, passes_through
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.verification.postmask._base_grade import CONFIRM_KEPT
from decoy_engine.verification.postmask._column_facts import (
    ColumnFacts,
    DetectorRate,
    column_facts,
    paired_batches,
)
from decoy_engine.verification.postmask._stream_input import TableBatches
from decoy_engine.verification.postmask.types import PolicyValidationFinding, ResidualPIIFinding

# Why a row is left, in words both findings use.
_WHY = "outside the 'when:' condition or in a key that is kept"

Column = tuple[str, str]


@dataclass(frozen=True)
class KeptRows:
    """One column's left rows. `masks` makes them when the column is graded, over the source rows
    and over the output rows, and nothing keeps them after. A source row the run removed is
    marked too, so the other rows of the two sides pair up. A child key that cannot be left whole
    because a key above it has a `when:` has no masks, only the name of that key in `parent`."""

    masks: Callable[[], tuple[np.ndarray, np.ndarray]] | None = None
    parent: str | None = None

    @classmethod
    def of(cls, source: np.ndarray, output: np.ndarray) -> KeptRows:
        return cls(lambda: (source, output))


@dataclass(frozen=True)
class Kept:
    """What a judged column left: how many output rows, the detectors that fire on them, and the
    replaced rows that kept a detected source value against a rule that cannot return it."""

    rows: int
    detectors: tuple[DetectorRate, ...] = ()
    # Every row of the column is left, so a dismissal of the column covers no replaced row.
    whole: bool = False
    survivor: DetectorRate | None = None
    parent: str | None = None


def must_change_columns(entries: Mapping[Column, Mapping[str, Any]]) -> dict[Column, MustChange]:
    """The configured columns where a detected cell left as it was is a failure on its own."""
    registry = get_default_registry()
    rules = {c: must_change(e, registry) for c, e in entries.items()}
    return {column: rule for column, rule in rules.items() if rule is not None}


def _advice(whole: bool) -> str:
    """What to do about a hit on left rows. A `post_scan.dismissed` entry names a column, not
    rows, so it is offered only where it cannot also silence a finding on replaced rows."""
    if whole:
        return CONFIRM_KEPT
    return (
        "This warning does not block. A post_scan.dismissed entry for this column would also "
        "cover the rows the rule replaces."
    )


# (table, column, source mask, output mask) -> the two sides holding only those rows; a None mask
# leaves that side out.
Subset = Callable[
    [str, str, "np.ndarray | None", np.ndarray], tuple[TableBatches | None, TableBatches]
]


def rows_of(table: TableBatches, column: str, mask: np.ndarray) -> TableBatches:
    """`column` of `table`, only the rows `mask` selects."""

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        offset = 0
        for batch in table.read(columns, batch_rows):
            yield batch.filter(pa.array(mask[offset : offset + batch.num_rows], type=pa.bool_()))
            offset += batch.num_rows

    schema = pa.schema([table.schema.field(table.schema.names.index(column))])
    answers = table.whole_answer(column)
    return TableBatches(
        table.name,
        schema,
        int(mask.sum()),
        read,
        table.bounded,
        whole_columns=answers,
        contracts=table.contracts,
        paired=table.paired,
    )


def judge_left_rows(
    facts: Mapping[str, Mapping[str, ColumnFacts]],
    kept: Mapping[Column, KeptRows],
    subset: Subset,
    *,
    strict: Mapping[Column, MustChange],
    scratch: Path,
    memory_limit: str,
) -> tuple[dict[str, dict[str, ColumnFacts]], dict[Column, Kept]]:
    """`facts` with the comparison and detectors of each column in `kept` taken over the rows the
    config replaces, and what the column left. A column whose rows cannot be split keeps its
    whole-column facts, so it is judged in full. `strict` holds the `must_change` rule of each
    column that has one."""
    judged = {table: dict(columns) for table, columns in facts.items()}
    left: dict[Column, Kept] = {}
    for (table, column), rows in kept.items():
        whole = judged.get(table, {}).get(column)
        if whole is None:
            continue
        if rows.masks is None:
            left[(table, column)] = Kept(0, parent=rows.parent)
            continue
        covered, survivor = whole, None
        detectors: tuple[DetectorRate, ...] = ()
        try:
            source_left, output_left = rows.masks()
            if len(output_left) != whole.output_rows:
                continue
            count, every = int(output_left.sum()), bool(output_left.all())
            source, output = subset(table, column, ~source_left, ~output_left)
            if (table, column) in strict:
                survivor = _survivor(source, output, column, strict[(table, column)])
            if count:
                covered = column_facts(
                    source,
                    output,
                    [column],
                    scratch=scratch,
                    memory_limit=memory_limit,
                    value_columns=(),
                    identity=output.identity,
                )[column]
                _, only_left = subset(table, column, None, output_left)
                detectors = column_facts(
                    None,
                    only_left,
                    [column],
                    scratch=scratch,
                    memory_limit=memory_limit,
                    value_columns=(),
                )[column].detectors
        except Exception as exc:
            if passes_through(exc):
                raise
            continue
        if count:
            judged[table][column] = replace(
                whole,
                comparable_rows=covered.comparable_rows,
                identical_rows=covered.identical_rows,
                bytes_identical=covered.bytes_identical,
                detectors=covered.detectors,
                identity_error=whole.identity_error or covered.identity_error,
                declared_sentinel_rows=covered.declared_sentinel_rows,
            )
        if count or survivor:
            left[(table, column)] = Kept(count, detectors, every, survivor)
    return judged, left


def _detected(series: Any, column: str, rule: MustChange) -> dict[str, int]:
    """Cells of `series` per detector: by the rule's own span matcher, or by any column
    detector where the rule replaces every cell."""
    hits: Counter[str] = Counter()
    if rule.spans is not None:
        for text in column_text(series):
            found = iter_spans(text, list(rule.spans), keep_partial_tails=True)
            for detector in {span.detector_id for span in found}:
                hits[detector] += 1
    else:
        with counting_scope() as counts:
            run_all_detectors(series, column)
        for count in counts:
            hits[count.detector_id] += count.hits
    return {detector: n for detector, n in hits.items() if n}


def _survivor(
    source: TableBatches | None, output: TableBatches, column: str, rule: MustChange
) -> DetectorRate | None:
    """The detector that matches the most output cells still equal to their source cell, with
    that number as `hits`; None when no such cell is detected."""
    if source is None or source.num_rows != output.num_rows:
        return None
    hits: dict[str, int] = {}
    cells = 0  # the covered cells that hold a value: the rate is out of these
    pairs = paired_batches(
        source.read([column], KEY_BATCH_ROWS),
        output.read([column], KEY_BATCH_ROWS),
        lambda: None,
    )
    for before, after in pairs:
        if before is None:
            continue
        cells += len(after) - after.column(0).null_count
        typed, published = output.sides(column, before.column(0), after.column(0))
        pairs_of_cells = zip(read_cells(typed), read_cells(published), strict=True)
        same = np.array([cells_same(x, y) for x, y in pairs_of_cells], dtype=bool)
        if not same.any():
            continue
        series = arrow_to_series(
            after.column(0).filter(pa.array(same, type=pa.bool_())),
            on_unrepresentable=postmask_not_inspectable,
            widen=True,
            types_mapper=exact_int_types_mapper,
            name=column,
        )
        series.name = column  # a filtered array loses its name
        with output.reading(column):
            found = _detected(series, column, rule)
        for detector, n in found.items():
            hits[detector] = hits.get(detector, 0) + n
    if not hits:
        return None
    detector = max(sorted(hits), key=lambda name: hits[name])
    return DetectorRate(detector, hits[detector] / max(cells, 1), "high", hits[detector])


def with_left_rows(
    finding: PolicyValidationFinding, fact: ColumnFacts, kept: Kept | None
) -> PolicyValidationFinding:
    """The policy verdict of a column with left rows. The warning for them takes the place of an
    informational verdict, and of one over replaced rows that hold no value. A verdict on an
    unchanged value stands and states how many rows are kept."""
    if kept is None:
        return finding
    if kept.rows and (finding.severity == "info" or fact.comparable_rows == 0):
        return PolicyValidationFinding(
            table=fact.table,
            column=fact.column,
            strategy=finding.strategy,
            severity="warning",
            source_distinct=fact.source_distinct,
            output_distinct=fact.output_distinct,
            bytes_identical=kept.rows == fact.output_rows and fact.bytes_identical,
            message=(
                f"{kept.rows} rows keep their source value on purpose ({_WHY}); "
                "they were not compared with the source."
            ),
        )
    if finding.severity == "info":
        return finding
    message = with_parent_note(finding.message, finding.severity, kept)
    if kept.rows:
        message = f"{message} {kept.rows} other rows are kept on purpose ({_WHY})."
    return replace(finding, message=message)


def with_parent_note(message: str, severity: str, kept: Kept | None) -> str:
    """`message`, and for a child key judged in full where to look when it does not pass."""
    if kept is None or kept.parent is None or severity == "info":
        return message
    return (
        f"{message} The parent key {kept.parent} has a 'when:' condition, so rows outside it "
        "keep their value in this column too. This check does not tell them apart: compare the "
        "rows whose key that condition leaves out."
    )


def left_findings(
    table: str, column: str, strategy: str | None, kept: Kept
) -> list[ResidualPIIFinding]:
    """The detector rows of one column with left rows: a failure for a replaced row that kept a
    detected value, and a warning, never a block, for a hit on the left rows."""
    found: list[ResidualPIIFinding] = []
    survivor = kept.survivor
    if survivor is not None:
        found.append(
            ResidualPIIFinding(
                table=table,
                column=column,
                detector_id=survivor.detector_id,
                match_rate=survivor.match_rate,
                severity="fail",
                configured_strategy=strategy,
                sample_match_count=survivor.hits,
                message=(
                    f"column matched {survivor.detector_id!r} in {survivor.hits} replaced rows "
                    f"that still hold their source value; strategy {strategy!r} replaces the "
                    "whole value, so the mask did not fire."
                ),
                source_compared=True,
            )
        )
    if kept.detectors:
        top = kept.detectors[0]
        found.append(
            ResidualPIIFinding(
                table=table,
                column=column,
                detector_id=top.detector_id,
                match_rate=top.match_rate,
                severity="warning",
                configured_strategy=strategy,
                sample_match_count=top.hits,
                message=(
                    f"column matched {top.detector_id!r}: {top.hits} matches among {kept.rows} "
                    f"kept rows, which stay unmasked on purpose ({_WHY}). {_advice(kept.whole)}"
                ),
            )
        )
    return found


def model_frames(
    frames: Mapping[str, Any], kept: Mapping[Column, KeptRows]
) -> tuple[dict[str, Any], list[tuple[str, int, bool, Any]]]:
    """For the model passes: the frames with each left cell blanked, and each column's left
    cells alone with their number and whether they are all of its rows."""
    covered = dict(frames)
    left: list[tuple[str, int, bool, Any]] = []
    for (table, column), rows in kept.items():
        frame = covered.get(table)
        if rows.masks is None or frame is None or column not in frame.columns:
            continue
        try:
            _, mask = rows.masks()
        except Exception as exc:
            if passes_through(exc):
                raise
            continue
        if not mask.any() or len(frame) != len(mask):
            continue
        only = frames[table].loc[mask, [column]]
        left.append((table, len(only), bool(mask.all()), only))
        frame = frame.copy()
        frame[column] = frame[column].mask(mask)
        covered[table] = frame
    return covered, left


def left_model_findings(
    findings: Sequence[ResidualPIIFinding], rows: int, whole: bool
) -> list[ResidualPIIFinding]:
    """A model pass over left cells only: each hit is a warning, whatever the strategy. A row
    with no detector says the pass could not run, and stays as it is."""
    return [
        finding
        if not finding.detector_id
        else replace(
            finding,
            severity="warning",
            message=(
                f"{finding.source} matched {finding.detector_id!r} among {rows} kept rows, which stay "
                f"unmasked on purpose ({_WHY}). {_advice(whole)}"
            ),
        )
        for finding in findings
    ]


def batch_subset(
    sources: Mapping[str, TableBatches], outputs: Mapping[str, TableBatches]
) -> Subset:
    def subset(
        table: str, column: str, source_rows: Any, output_rows: Any
    ) -> tuple[TableBatches | None, TableBatches]:
        source = sources.get(table)
        if source_rows is None or source is None or column not in source.schema.names:
            source = None
        else:
            source = rows_of(source, column, source_rows)
        return source, rows_of(outputs[table], column, output_rows)

    return subset
