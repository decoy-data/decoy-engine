"""The one baseline of the column checks over sources a run typed: which source rows survive into
the output, and what an unchanged cell can look like.

Rows are validated here: a source less the rows the run recorded as removed must count what the
output counts, or the report blocks. A cell left as it was can be published
as its typed value or as the text it was written as, so where the output holds that text the
source side holds it too, and every comparison reads the one column."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.internal.cell_identity import repeats
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.verification.postmask._contracts import TypedOrText
from decoy_engine.verification.postmask._stream_input import TableBatches

Columns = Mapping[str, Collection[str]]


@dataclass(frozen=True)
class TypedRun:
    """What a run that typed its sources tells the column checks: the rows it removed from each
    output after masking, the source text it kept, and the typed columns whose text an unchanged
    cell can be published as."""

    removed: Mapping[str, Collection[int]] = field(default_factory=dict)
    texts: Mapping[str, pa.Table] = field(default_factory=dict, repr=False)
    spelled: Columns = field(default_factory=dict)


_ROWS = "post_scan_rows_do_not_line_up"
_TEXT = "post_scan_source_text_is_missing"
_SENTINELS = "post_scan_source_text_not_compared_with_sentinels"


def _stayed(rows: int, removed: Collection[int], published: int) -> tuple[bool, np.ndarray | None]:
    """Whether `rows` less the `removed` ones count what was `published`, and which rows stayed:
    None when no row was removed, so a table that lost nothing costs no array per row."""
    if not removed:
        return rows == published, None
    keep = np.ones(rows, dtype=bool)
    keep[list(removed)] = False
    return int(keep.sum()) == published, keep


def blocked(report: dict[str, Any], problem: str | None) -> dict[str, Any]:
    """`report`, failed as a whole where the baseline could not be made: never a clean result."""
    if problem is not None:
        report["pass_failed_with"] = report.get("pass_failed_with") or problem
    return report


def _holds_text(cells: Any) -> bool:
    return any(isinstance(c, str) for c in cells if not is_null_cell(c))


def _either(typed: Any, written: np.ndarray, out: Any, stayed: np.ndarray | None) -> Any:
    """`typed`, holding the written text in the rows whose output cell is that text."""
    rows = np.arange(len(typed)) if stayed is None else np.flatnonzero(stayed)
    same = repeats(out, written[rows])
    if not same.any():
        return typed
    merged = typed.astype(object)
    merged.iloc[rows[same]] = written[rows[same]]
    return merged


def as_written(
    sources: Mapping[str, Any],
    outputs: Mapping[str, Any],
    typed: TypedRun | None,
    declared: Collection[tuple[str, str]],
) -> tuple[Mapping[str, Any], Mapping[str, Any], str | None]:
    """The sources with the written text where the output repeats it, over all their rows, the
    same without the removed rows (each beside its output row), and what could not be made.
    Sources nobody typed come back as given."""
    if typed is None:
        return sources, sources, None
    whole, lined = dict(sources), dict(sources)
    problems: list[str] = []
    for name in [n for n in outputs if n in sources]:
        frame, out = sources[name], outputs[name]
        agree, stayed = _stayed(len(frame), typed.removed.get(name, ()), len(out))
        if not agree:
            problems.append(_ROWS)
        else:
            for column in typed.spelled.get(name, ()):
                sentinels = (name, column) in declared
                frame, why = _written_back(frame, out, column, stayed, typed.texts.get(name))
                # A declared contract admits no preserved dates, so no run reaches this.
                problems += [why] if why else [_SENTINELS] if sentinels else []
            whole[name] = frame
            lined[name] = frame if stayed is None else frame[stayed]
    return whole, lined, problems[0] if problems else None


def _written_back(
    frame: Any, out: Any, column: str, stayed: np.ndarray | None, held: pa.Table | None
) -> tuple[Any, str | None]:
    """`frame` with `column` as it is compared, and why its text could not be. A column absent
    from either side is named by the policy check."""
    if column not in frame.columns or column not in out.columns or not _holds_text(out[column]):
        return frame, None
    if held is None or column not in held.column_names or held.num_rows != len(frame):
        return frame, _TEXT
    written = held.column(column).to_numpy(zero_copy_only=False)
    merged = _either(frame[column], written, out[column], stayed)
    return (frame if merged is frame[column] else frame.assign(**{column: merged})), None


def _without_removed(
    table: TableBatches, stayed: np.ndarray | None, published: int
) -> TableBatches:
    """`table` without the removed rows."""
    if stayed is None or stayed.all():
        return table

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        offset = 0
        for batch in table.read(columns, batch_rows):
            yield batch.filter(pa.array(stayed[offset : offset + batch.num_rows], pa.bool_()))
            offset += batch.num_rows

    return replace(table, num_rows=published, read=read, resident=None)


def batch_baseline(
    sources: Mapping[str, TableBatches],
    outputs: Mapping[str, TableBatches],
    removed: Mapping[str, Collection[int]],
    paired: Columns,
) -> tuple[dict[str, TableBatches], dict[str, TableBatches], str | None]:
    """For sources read in batches: the sources without the removed rows, the outputs with the
    comparison of each column that `sources` reads as a pair, and what could not be made."""
    lined, compared = dict(sources), dict(outputs)
    problem: str | None = None
    for name in [n for n in outputs if n in sources]:
        source, out = sources[name], outputs[name]
        agree, stayed = _stayed(source.num_rows, removed.get(name, ()), out.num_rows)
        if not agree:
            problem = _ROWS
        else:
            lined[name] = _without_removed(source, stayed, out.num_rows)
        pairs = {c: TypedOrText() for c in paired.get(name, ())}
        if pairs:
            compared[name] = replace(out, contracts={**out.contracts, **pairs}, identity=None)
    return lined, compared, problem


def typed_side(table: TableBatches, column: str) -> TableBatches:
    """`column` of `table` by its typed value: a count of source values never counts the text
    a pair carries beside them."""
    if column not in table.paired:
        return table
    kind = table.schema.field(column).type

    def read(columns: Sequence[str], batch_rows: int) -> Iterator[pa.RecordBatch]:
        for batch in table.read([column], batch_rows):
            yield pa.RecordBatch.from_arrays([batch.column(0).field("typed")], names=[column])

    schema = pa.schema([pa.field(column, kind.field("typed").type)])
    return replace(table, schema=schema, read=read, resident=None)
