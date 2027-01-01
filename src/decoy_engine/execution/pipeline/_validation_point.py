"""The one place a route hands its rows to the run's validators, and the seal that waits for them.

Full-frame judges the rendered output beside the typed source rows masking read, after the rows a
cast or a format quarantine removed are gone from both. Every bounded route gives the session
exactly that pair, from the place that holds both halves:

* ``judge_table``: a route that holds one table whole (sequential), right after it renders.
* ``open_pair_feed``: a route that masks a table batch by batch (the out-of-core drivers, the
  streamed chunked lane). The session never reads a source itself, so a compared table that no
  route paired fails closed.
* ``judge_then_seal``: the run's verdict, then the declared-casting seal. It is the only caller of
  ``cast_run.finish()``, so no route can seal a quarantine artifact before its checks have spoken.

Established methodology: a single policy enforcement point (complete mediation) guarded by an
architectural fitness function (``tests/sentry/test_validation_point_sites.py``).
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.errors import ValidatorStateError
from decoy_engine.execution._chunked_input import _FixedSchemaChunks
from decoy_engine.validators import ValidationSession, active_validation_session

__all__ = ["PairFeed", "judge_table", "judge_then_seal", "open_pair_feed", "pair_chunks"]


def _as_table(rows: pa.Table | pa.RecordBatch) -> pa.Table:
    return rows if isinstance(rows, pa.Table) else pa.Table.from_batches([rows])


def _kept(typed: pa.Table, kept: list[int] | None) -> pa.Table:
    return typed if kept is None else typed.take(pa.array(kept, pa.int64()))


def judge_table(
    table: str, typed: pa.Table, rendered: pa.Table, kept: list[int] | None = None
) -> None:
    """Judge one whole table: ``rendered`` beside the ``typed`` rows it came from.

    ``kept`` is the format quarantine's surviving row indices, applied to ``typed`` so the pair
    stays aligned. No-op without a bound session."""
    from decoy_engine.execution.pipeline.post_scan import active_gate

    if (gate := active_gate()) is not None:
        gate.note_source(table, typed, kept)  # the baseline of a collected run's checks
    session = active_validation_session()
    if session is not None:
        session.observe(table, rendered, _kept(typed, kept))


@dataclass
class PairFeed:
    """Feeds one table's (typed batch, masked batch) pairs to the checks that compare them."""

    session: ValidationSession
    table: str
    cast_run: Any

    def add(self, typed: pa.Table | pa.RecordBatch, masked: pa.Table | pa.RecordBatch) -> None:
        """A declared table is judged as it is published: the masked batch rendered, without
        recording anything, beside the typed rows that survived the render."""
        typed_t, view = _as_table(typed), _as_table(masked)
        if self.cast_run is not None and self.table in self.cast_run.tables():
            from decoy_engine.declared_casting import CastBatch

            probe = CastBatch(typed_t, list(range(view.num_rows)), 0, None)
            view, kept = self.cast_run.format_batch(self.table, view, probe, record=False)
            typed_t = _kept(typed_t, kept)
        self.session.observe_pair(self.table, typed_t, view)


def open_pair_feed(table: str, cast_run: Any = None) -> PairFeed | None:
    """The feed for ``table`` when a check compares it to its source, else None.

    Opening it marks the table pair-fed at once, so a published batch that reaches the session
    before the first pair never feeds the compared checks without their source rows."""
    session = active_validation_session()
    if session is None or table not in session.paired_tables():
        return None
    session.begin_pair(table)
    return PairFeed(session, table, cast_run)


def pair_chunks(
    table: str, inputs: Iterable[pa.Table]
) -> tuple[Iterable[pa.Table], Callable[[Iterable[pa.Table]], Iterable[pa.Table]]]:
    """Tee a chunked lane: ``inputs`` as the masker pulls them, and a wrapper for the masked
    chunks that pairs each one with the same number of input rows from the front of the queue.

    The masker keeps row order and drops no row (a row error fails the run), so the rows at the
    front of the queue are the rows each masked chunk came from. Only the chunks in flight are
    held. Tee the source's own rows, before any key substitution. With no compared check on
    ``table`` both pass through untouched."""
    feed = open_pair_feed(table)
    if feed is None:
        return inputs, lambda masked: masked
    queue: deque[pa.Table] = deque()

    def pulled() -> Iterator[pa.Table]:
        for chunk in inputs:
            queue.append(_as_table(chunk))
            yield chunk

    # The dispatcher keys its fast path on the producer type, so a plain generator would move
    # the whole table to pandas and change the bytes. Keep the schema guarantee and the close.
    teed: Iterable[pa.Table] = (
        _FixedSchemaChunks(inputs.source_schema, pulled, inputs.close)
        if isinstance(inputs, _FixedSchemaChunks)
        else pulled()
    )

    def take(rows: int) -> pa.Table:
        parts: list[pa.Table] = []
        while rows > 0 and queue:
            head = queue[0]
            if head.num_rows <= rows:
                parts.append(queue.popleft())
                rows -= head.num_rows
            else:
                parts.append(head.slice(0, rows))
                queue[0] = head.slice(rows)
                rows = 0
        if rows > 0:
            raise ValidatorStateError(
                code=reasons.runtime.VALIDATOR_SOURCE_PAIRING_MISMATCH,
                message=f"the source rows for table {table!r} do not match the published rows.",
            )
        return parts[0] if len(parts) == 1 else pa.concat_tables(parts)

    def paired(masked: Iterable[pa.Table]) -> Iterator[pa.Table]:
        for chunk in masked:
            feed.add(take(chunk.num_rows), chunk)
            yield chunk

    return teed, paired


def judge_then_seal(
    cast_run: Any,
    metrics: dict[str, Any],
    *,
    sink: Any = None,
    outputs: Mapping[str, pa.Table] | None = None,
) -> Any:
    """Judge the run, then seal its declared-casting quarantine; returns the retrieval token.

    Resident outputs no route fed are fed without a source (a compared one fails closed), and
    ``sink``'s staged tables must all have been seen. A failing check raises here, before the
    seal, so a rejected run leaves no sealed artifact. The post-scan verdict on resident outputs
    is taken here too, before the seal; a staged run's verdict comes at its commit, and its route
    aborts the cast run when that blocks."""
    from decoy_engine.execution.pipeline.post_scan import active_gate

    session = active_validation_session()
    if session is not None:
        session.observe_unobserved(outputs or {}, {})
        staged = getattr(sink, "staged_tables", None)
        session.close(published=staged() if callable(staged) else ())
    if (gate := active_gate()) is not None:
        gate.verdict_before_seal(outputs or {})
    if cast_run is None:
        return None
    metrics["declared_casting"], token = cast_run.finish()
    return token
