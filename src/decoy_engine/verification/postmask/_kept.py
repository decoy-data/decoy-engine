"""Rows a config leaves as they were on purpose, and how the post-scan judges them.

A `when:` condition leaves the rows outside it, and a child key leaves the rows whose parent key
was not replaced. The caller says which rows those are (`KeptRows`). The detectors and the
source comparison of a column then read only the other rows, under the same rules as a column
with no such rows. The left rows are reported as a warning with their number, never compared and
never silent. Distinct counts stay those of the whole column, so the constant-source exemption
does not widen.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.profiling import passes_through
from decoy_engine.verification.postmask._base_grade import CONFIRM_KEPT
from decoy_engine.verification.postmask._column_facts import (
    ColumnFacts,
    DetectorRate,
    column_facts,
)
from decoy_engine.verification.postmask._stream_input import TableBatches
from decoy_engine.verification.postmask.types import PolicyValidationFinding, ResidualPIIFinding

# Why a row is left, in words both findings use.
_WHY = "outside the 'when:' condition or taking a key that is kept"

Column = tuple[str, str]


@dataclass(frozen=True)
class KeptRows:
    """One column's left rows as masks over the source rows and over the output rows. The two
    differ in length only when the run removed rows."""

    source: np.ndarray
    output: np.ndarray


@dataclass(frozen=True)
class Kept:
    """What a judged column left: how many output rows, and the detectors that fire on them."""

    rows: int
    detectors: tuple[DetectorRate, ...]
    # Every row of the column is left, so a dismissal of the column covers no replaced row.
    whole: bool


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
    return TableBatches(table.name, schema, int(mask.sum()), read, table.bounded)


def judge_left_rows(
    facts: Mapping[str, Mapping[str, ColumnFacts]],
    kept: Mapping[Column, KeptRows],
    subset: Subset,
    *,
    scratch: Path,
    memory_limit: str,
) -> tuple[dict[str, dict[str, ColumnFacts]], dict[Column, Kept]]:
    """`facts` with the comparison and detectors of each column in `kept` taken over the rows the
    config replaces, and what the column left. A column whose rows cannot be split keeps its
    whole-column facts, so it is judged in full."""
    judged = {table: dict(columns) for table, columns in facts.items()}
    left: dict[Column, Kept] = {}
    for (table, column), rows in kept.items():
        whole = judged.get(table, {}).get(column)
        if whole is None or len(rows.output) != whole.output_rows or not rows.output.any():
            continue
        try:
            source, output = subset(table, column, ~rows.source, ~rows.output)
            covered = column_facts(
                source,
                output,
                [column],
                scratch=scratch,
                memory_limit=memory_limit,
                value_columns=(),
                identity=output.identity,
            )[column]
            _, only_left = subset(table, column, None, rows.output)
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
        judged[table][column] = replace(
            whole,
            comparable_rows=covered.comparable_rows,
            identical_rows=covered.identical_rows,
            bytes_identical=covered.bytes_identical,
            detectors=covered.detectors,
            identity_error=whole.identity_error or covered.identity_error,
            declared_sentinel_rows=covered.declared_sentinel_rows,
        )
        left[(table, column)] = Kept(int(rows.output.sum()), detectors, bool(rows.output.all()))
    return judged, left


def left_policy_finding(fact: ColumnFacts, strategy: str, rows: int) -> PolicyValidationFinding:
    """The warning every column with left rows gets, unless its replaced rows fail."""
    return PolicyValidationFinding(
        table=fact.table,
        column=fact.column,
        strategy=strategy,
        severity="warning",
        source_distinct=fact.source_distinct,
        output_distinct=fact.output_distinct,
        bytes_identical=rows == fact.output_rows and fact.bytes_identical,
        message=(
            f"{rows} rows keep their source value on purpose ({_WHY}); "
            "they were not compared with the source."
        ),
    )


def left_residual_finding(
    table: str, column: str, strategy: str | None, kept: Kept
) -> ResidualPIIFinding:
    """A detector hit on the left rows: a warning, never a block."""
    top = kept.detectors[0]
    return ResidualPIIFinding(
        table=table,
        column=column,
        detector_id=top.detector_id,
        match_rate=top.match_rate,
        severity="warning",
        configured_strategy=strategy,
        sample_match_count=int(top.match_rate * kept.rows),
        message=(
            f"column matched {top.detector_id!r} in {kept.rows} rows that stay unmasked on "
            f"purpose ({_WHY}). {_advice(kept.whole)}"
        ),
    )


def model_frames(
    frames: Mapping[str, Any], kept: Mapping[Column, KeptRows]
) -> tuple[dict[str, Any], list[tuple[str, int, bool, Any]]]:
    """For the model passes: the frames with each left cell blanked, and each column's left
    cells alone with their number and whether they are all of its rows."""
    covered = dict(frames)
    left: list[tuple[str, int, bool, Any]] = []
    for (table, column), rows in kept.items():
        frame = covered.get(table)
        if frame is None or column not in frame.columns or len(frame) != len(rows.output):
            continue
        only = frames[table].loc[rows.output, [column]]
        left.append((table, len(only), bool(rows.output.all()), only))
        frame = frame.copy()
        frame[column] = frame[column].mask(rows.output)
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
                f"{finding.source} matched {finding.detector_id!r} in the {rows} rows that stay "
                f"unmasked on purpose ({_WHY}). {_advice(whole)}"
            ),
        )
        for finding in findings
    ]
