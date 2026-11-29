"""The validation session: one run's validators, fed span by span.

A session opens every configured ``validators:`` entry as a fold, takes the published rows of
each table as spans, and builds the one ``ValidationReport`` at ``finish``. It owns the
bookkeeping the folds share: the row offset of each table, the source rows that pair with a
published span, the completion of a table, the key-state ceiling and the time spent.

Three named entry points feed it, over one core, so a caller never passes a mode flag:

* ``observe`` takes one complete resident table.
* ``observe_published`` takes the next batch of a table that is being written.
* ``observe_pair`` takes a batch together with its source batch, for a route that already holds
  the raw rows (the out-of-core join).

Established methodology: Apache Beam combine functions (an accumulator fed one element group at
a time, one output at the end) and Great Expectations results (an exact `unexpected_count`
beside a capped sample of indices).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.errors import ValidatorFailedError, ValidatorStateError
from decoy_engine.validators._fold import KeyStateBudget, assemble_report, finding_index_cap
from decoy_engine.validators._registry import build_fold
from decoy_engine.validators._types import (
    RowSpan,
    ValidationReport,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from decoy_engine.validators._fold import Fold


# Rows per source batch when a lazy source is read to pair with its published rows.
_BATCH_ROWS = 65_536

_ACTIVE: ContextVar[ValidationSession | None] = ContextVar("decoy_validation_session", default=None)


def active_validation_session() -> ValidationSession | None:
    """The session bound to this run, or None outside ``bind_validation_session``."""
    return _ACTIVE.get()


@contextmanager
def bind_validation_session(
    config: dict[str, Any], *, key_state_budget: Callable[[], int | None]
) -> Iterator[ValidationSession | None]:
    """Bind one session for the run, or bind nothing when the config has no validators.

    ``key_state_budget`` resolves the keyed folds' ceiling; it runs only when a session opens.
    Opening validates every entry before any source is read, so a bad pattern or an unknown
    validator name fails at the start of the run. Either way the scope owns the binding: a
    nested run (a provider that starts a job) never sees its caller's session, and the caller's
    is back when the scope ends.
    """
    if not config.get("validators"):
        token = _ACTIVE.set(None)
        try:
            yield None
        finally:
            _ACTIVE.reset(token)
        return
    session = ValidationSession(config, key_state_budget_bytes=key_state_budget())
    token = _ACTIVE.set(session)
    try:
        yield session
        # A clean exit enforces the verdict: a caller that never judged the run's tables cannot
        # leave the scope with rejected rows in hand. A caller that already called `close` has
        # had its verdict (it raised, or returned the report), so it is not asked twice.
        if not session.close_attempted:
            session.close()
    finally:
        _ACTIVE.reset(token)


def close_resident_validation(outputs: Mapping[str, pa.Table]) -> None:
    """Judge a no-sink route's outputs before it seals or publishes anything (no-op without a
    bound session). Raises ``ValidatorFailedError`` on a failing check."""
    session = _ACTIVE.get()
    if session is not None:
        session.complete_resident(outputs)


def paired_session(table: str) -> ValidationSession | None:
    """The run's session when a check compares ``table``'s output to its source, else None.

    A route that already holds the raw batch beside the published one feeds the session through
    ``observe_pair`` when this returns a session, and skips the call when it does not.
    """
    session = _ACTIVE.get()
    return session if session is not None and table in session.paired_tables() else None


def run_resident_validation(
    outputs: Mapping[str, pa.Table], config: dict[str, Any], sources: Mapping[str, Any]
) -> ValidationReport | None:
    """Validate resident outputs and return the report, or None when no validators are configured.

    With a session bound to the run the outputs go through it, so the run's one report covers
    them; without one this is the whole-table ``validate`` call.
    """
    if not config.get("validators"):
        return None
    session = active_validation_session()
    if session is None:
        from decoy_engine.validators import _registry

        return _registry.validate(dict(outputs), config, sources=dict(sources))
    session.observe_unobserved(outputs, sources)
    return session.finish()


class _SourceCursor:
    """The source rows that pair with a table's published batches, read once and in order.

    A lazy source is read a second time here, narrowed to the columns a check compares, one batch
    at a time. ``take`` hands out exactly as many rows as the sink just received, so the cursor
    never holds more than one source batch beyond the span it returns.
    """

    def __init__(self, source: Any, columns: list[str] | None, batch_rows: int) -> None:
        self._source = source
        self._columns = columns
        self._batch_rows = batch_rows
        self._batches: Iterator[pa.RecordBatch] | None = None
        self._rest: pa.Table | None = None
        self.started = False

    def _schema(self) -> pa.Schema:
        schema: pa.Schema = self._source.schema
        if self._columns is None:
            return schema
        return pa.schema([schema.field(c) for c in self._columns if c in schema.names])

    def _next(self) -> pa.Table | None:
        if self._batches is None:
            self.started = True
            self._batches = iter(self._source.iter_batches(self._batch_rows, columns=self._columns))
        for batch in self._batches:
            if batch.num_rows:
                return pa.Table.from_batches([batch])
        return None

    def take(self, count: int) -> pa.Table:
        """The next ``count`` source rows, or a mismatch when the source runs out first."""
        self.started = True
        parts: list[pa.Table] = []
        need = count
        while need > 0:
            if self._rest is None or self._rest.num_rows == 0:
                self._rest = self._next()
                if self._rest is None:
                    raise _pairing_mismatch()
            used = min(need, self._rest.num_rows)
            parts.append(self._rest.slice(0, used))
            self._rest = self._rest.slice(used)
            need -= used
        if not parts:
            return self._schema().empty_table()
        return parts[0] if len(parts) == 1 else pa.concat_tables(parts)

    def exhausted(self) -> bool:
        """True when every source row has been handed out."""
        if self._rest is not None and self._rest.num_rows:
            return False
        self._rest = self._next()
        return self._rest is None


def _pairing_mismatch(table: str | None = None) -> ValidatorStateError:
    where = "a table" if table is None else f"table {table!r}"
    return ValidatorStateError(
        code=reasons.runtime.VALIDATOR_SOURCE_PAIRING_MISMATCH,
        message=f"the source rows for {where} do not match the published rows.",
    )


class ValidationSession:
    """One run's validators. Open it, feed it spans, finish it once.

    Args:
        config: The pipeline config dict; the ``validators:`` list and the quarantine setting
            are read from it.
        sources: Read-only pre-mask source tables by name. A table that arrives through
            ``observe_published`` is paired with the rows of its source at the same positions
            (a zero-copy slice).
        key_state_budget_bytes: Ceiling for the state the keyed folds retain, or None for no
            ceiling (a resident run already holds the tables).

    Raises:
        ValueError: A validator entry is malformed, unknown or has bad parameters.
    """

    def __init__(
        self,
        config: dict[str, Any],
        *,
        sources: dict[str, pa.Table] | None = None,
        key_state_budget_bytes: int | None = None,
    ) -> None:
        self._held: dict[str, Any] = dict(sources or {})
        cap = finding_index_cap(config)
        budget = self._budget = KeyStateBudget(key_state_budget_bytes)
        entries: list[Any] = config.get("validators") or []
        self._names: list[str] = []
        self._folds: list[Fold] = []
        for index, entry in enumerate(entries):
            name, fold = build_fold(
                entry, config, cap=cap, budget=budget, sources=sources, index=index
            )
            self._names.append(name)
            self._folds.append(fold)
        self._rows: dict[str, int] = {}
        self._pair_rows: dict[str, int] = {}
        self._paired_fed: set[str] = set()
        self._fold_paired = [fold.paired_tables() for fold in self._folds]
        self._complete: set[str] = set()
        # Plan section 3a: completion is not judgement. A fed table is judged by a caller that
        # records this session's verdict, or else by `close`; an external verdict and a deferral
        # each name the owner that answers for the table.
        self._judged: set[str] = set()
        self._external: set[str] = set()
        self._deferred: set[str] = set()
        self._explicit_source_rows: dict[str, int] = {}
        self._elapsed = 0.0
        self._report: ValidationReport | None = None
        self._fingerprint = _fingerprint(config)
        self._close_attempted = False
        self._refused = False
        self._caller_sources: dict[str, Any] = {}

    @property
    def close_attempted(self) -> bool:
        """True once ``close`` has run, whether it returned or raised."""
        return self._close_attempted

    def owns(self, config: Mapping[str, Any]) -> bool:
        """True when this session judges exactly what ``config`` configures.

        Compares the entries and every key they read (tables, relationships, quarantine), with
        types preserved. A config that configures no check is owned by any session. ``config``
        must hold plain dicts and lists.
        """
        if judging_config(config) is None:
            return True
        theirs = _fingerprint(config)
        return theirs is not None and theirs == self._fingerprint

    def observe(self, table: str, output: pa.Table, source: pa.Table | None = None) -> None:
        """Feed one complete resident table, then mark it complete.

        The first complete observer of a table owns its folds. A later observer of the same
        table adds nothing, so a table reached by two completion steps is never counted twice.
        """
        if table in self._complete:
            return
        if source is not None:
            self._explicit_source_rows[table] = source.num_rows
        self._feed(
            table, output, self._source_rows(table, source, self._rows.get(table, 0), output)
        )
        self._complete_table(table)

    def observe_published(self, table: str, batch: pa.RecordBatch | pa.Table) -> None:
        """Feed the next batch of a table being written, in row order."""
        offset = self._rows.get(table, 0)
        self._feed(table, batch, self._source_rows(table, None, offset, batch))

    def observe_pair(
        self, table: str, source: pa.RecordBatch | pa.Table, output: pa.RecordBatch | pa.Table
    ) -> None:
        """Feed a published batch with the raw batch it came from, to the checks that compare them.

        A route that already holds the raw rows (the out-of-core join) feeds the paired checks
        here, so every other feed of this table leaves those checks alone and no row is
        compared twice.
        """
        if self._report is not None:
            raise ValueError("the validation session is finished; open a new one")
        self._paired_fed.add(table)
        started = time.perf_counter()
        span = RowSpan(self._pair_rows.get(table, 0), output, source)
        for fold, paired in zip(self._folds, self._fold_paired, strict=True):
            if table in paired:
                fold.add(table, span)
        self._pair_rows[table] = span.offset + output.num_rows
        self._elapsed += time.perf_counter() - started

    def observe_written(self, table: str, data: pa.Table) -> None:
        """A sink took one whole table: feed it, then it is complete."""
        self.observe(table, data)

    def observe_written_end(self, table: str, schema: pa.Schema) -> None:
        """A sink took a table's last batch. A table with no batch is an empty published table."""
        if table not in self._rows:
            self._feed(table, schema.empty_table(), self._source_rows(table, None, 0, None))
        self._complete_table(table)

    def bind_sources(self, sources: Mapping[str, Any]) -> None:
        """Offer the run's sources to the checks that compare output to input.

        Only the tables a paired check reads are kept. A resident table is sliced at the
        published offset; a lazy source is read in batches, narrowed to the compared columns,
        when its table is written.
        """
        self._caller_sources = dict(sources)
        for table in self.paired_tables():
            source = sources.get(table)
            if source is None or table in self._explicit_source_rows:
                continue
            if isinstance(source, pa.Table):
                self._held[table] = source
            elif hasattr(source, "iter_batches"):
                self._held[table] = _SourceCursor(source, self._paired_columns(table), _BATCH_ROWS)

    def tee_reader(self) -> Callable[[str, pa.Table], None] | None:
        """The callback a loader-backed route tells each table it loads, or None when no check
        compares output to input. It keeps the compared columns only, as the route read them."""
        wanted = self.paired_tables()
        if not wanted:
            return None

        def tee(name: str, table: pa.Table) -> None:
            if name in wanted and name not in self._held:
                columns = self._paired_columns(name)
                keep = [c for c in (columns or table.column_names) if c in table.column_names]
                self._held[name] = table.select(keep)

        return tee

    def _paired_columns(self, table: str) -> list[str] | None:
        """The columns the paired checks compare for ``table``, or None to read them all."""
        found: set[str] = set()
        for fold, paired in zip(self._folds, self._fold_paired, strict=True):
            if table not in paired:
                continue
            columns = getattr(fold, "paired_columns", None)
            if columns is None:
                return None
            found |= columns(table)
        return sorted(found)

    def observe_unobserved(
        self, outputs: Mapping[str, pa.Table], sources: Mapping[str, pa.Table]
    ) -> bool:
        """Feed every resident table no observer has completed. True when it fed any."""
        fed = False
        for table, output in outputs.items():
            if table not in self._complete:
                source = sources.get(table)
                self.observe(table, output, source if isinstance(source, pa.Table) else None)
                fed = True
        return fed

    def observe_source_batches(
        self,
        table: str,
        output: pa.Table,
        source_batches: Iterable[pa.RecordBatch],
        source_schema: pa.Schema,
    ) -> None:
        """Feed one complete resident table against its source read batch by batch.

        The source is never held whole: each batch is paired with the output rows at the same
        positions, then the table is marked complete.
        """
        if table in self._complete:
            return
        offset = 0
        for batch in source_batches:
            if offset + batch.num_rows > output.num_rows:
                break
            self._feed(table, output.slice(offset, batch.num_rows), batch)
            offset += batch.num_rows
        else:
            if offset == output.num_rows:
                if offset == 0:
                    self._feed(table, output, source_schema.empty_table())
                self._explicit_source_rows[table] = offset
                self._complete_table(table)
                return
        raise ValidatorStateError(
            code=reasons.runtime.VALIDATOR_SOURCE_PAIRING_MISMATCH,
            message=f"the source rows for table {table!r} do not match the published rows.",
        )

    def complete_resident(
        self, outputs: Mapping[str, pa.Table], sources: Mapping[str, Any] | None = None
    ) -> ValidationReport:
        """Feed every resident output no earlier observer completed, then judge the run.

        A route that returns its tables (no sink) calls this before it seals or publishes
        anything, so a failing check stops the run while nothing durable exists. A table already
        fed is not fed again, and ``close`` is idempotent, so the dispatcher's later call over
        the same outputs only returns the report.

        Raises:
            ValidatorFailedError: A finding falls on a table no caller judged.
        """
        available = self._caller_sources if sources is None else sources
        wanted = self.paired_tables() - self.paired_fed_tables()
        every = self.reads_every_source()
        resident: dict[str, Any] = {}
        for name in self.unobserved_tables(outputs):
            source = available.get(name) if name in wanted or every else None
            if isinstance(source, pa.Table):
                resident[name] = source
            elif source is not None and name in wanted and hasattr(source, "iter_batches"):
                self.observe_source_batches(
                    name, outputs[name], source.iter_batches(_BATCH_ROWS), source.schema
                )
        self.observe_unobserved(outputs, resident)
        return self.close()

    def unobserved_tables(self, tables: Iterable[str]) -> list[str]:
        """The names in ``tables`` no observer has completed."""
        return [table for table in tables if table not in self._complete]

    def paired_tables(self) -> frozenset[str]:
        """The tables a check reads a source for, so a caller loads only those sources."""
        return frozenset().union(*(fold.paired_tables() for fold in self._folds))

    def retained_bytes(self) -> int:
        """Bytes the checks hold between batches: the kept row positions plus the keyed state.

        A streamed run keeps at most ``FINDING_INDEX_CAP`` positions per finding and a key state
        bounded by the validation budget, whatever the table size."""
        held = sum(getattr(fold, "retained_bytes", lambda: 0)() for fold in self._folds)
        return int(held) + self._budget.used

    def paired_fed_tables(self) -> frozenset[str]:
        """The tables whose paired checks ``observe_pair`` already fed."""
        return frozenset(self._paired_fed)

    def reads_every_source(self) -> bool:
        """True when a whole-table function is open: it may read the source of any table."""
        return any(getattr(fold, "reads_sources", False) for fold in self._folds)

    def table_complete(self, table: str) -> None:
        """The table has delivered every row; keyed folds may resolve what waited on it.

        Completion is not a judgement: ``close`` refuses a completed table nobody fed or judged.
        """
        self._complete_table(table)

    def defer(self, tables: Iterable[str], *, owner: str) -> None:
        """Leave ``tables`` to ``owner``, which commits to feeding them before ``close``."""
        _require_owner(owner)
        self._require_open()
        self._deferred |= set(tables)

    def record_external_verdict(self, tables: Iterable[str], *, owner: str) -> None:
        """``owner`` judged ``tables`` itself and fails the run on any finding; they are complete."""
        _require_owner(owner)
        self._require_open()
        for table in tables:
            self._external.add(table)
            self._complete_table(table)

    def record_verdict(self, report: ValidationReport) -> None:
        """A judge acted on ``report``: it raised, or quarantine covered the failure.

        Only this session's own report settles its tables, so a stale or foreign report leaves
        them for ``close``.
        """
        if report is self._report:
            self._judged |= self._rows.keys()

    def unjudged_tables(self) -> list[str]:
        """Fed tables no judge has acted on yet."""
        return sorted(t for t in self._rows if t not in self._judged and t not in self._external)

    def close(self, published: Iterable[str] = ()) -> ValidationReport:
        """Finish, then judge every fed table no caller judged, whoever fed it.

        ``published`` names the tables a sink holds staged for commit; one the session never
        saw reached the sink around the write proxy and is refused like any unobserved table.

        Raises:
            ValidatorStateError: A table was completed or deferred but never fed or judged
                (``validator_table_not_observed``).
            ValidatorFailedError: A finding falls on a table no caller judged or vouched for.
        """
        self._close_attempted = True
        report = self.finish()
        unseen = sorted(
            (self._complete | self._deferred | set(published)) - self._rows.keys() - self._external
        )
        if unseen:
            raise ValidatorStateError(
                code=reasons.runtime.VALIDATOR_TABLE_NOT_OBSERVED,
                message=f"no validator saw the rows of table {unseen[0]!r}.",
            )
        if self._refused:
            raise ValidatorFailedError(report)
        settled = self._judged | self._external
        self._judged |= self._rows.keys()
        if not report.passed and any(f.table not in settled for f in report.findings):
            # Remembered, so a second `close` raises the same verdict instead of reporting it.
            self._refused = True
            raise ValidatorFailedError(report)
        return report

    def _require_open(self) -> None:
        """A table cannot be left to an owner once the session has given its verdict."""
        if self._close_attempted or self._report is not None:
            raise ValidatorStateError(
                code=reasons.runtime.VALIDATOR_SESSION_UNAVAILABLE,
                message="the validation session is closed; it cannot take a table from an owner.",
            )

    def _source_rows(
        self,
        table: str,
        explicit: pa.Table | None,
        offset: int,
        output: pa.RecordBatch | pa.Table | None,
    ) -> pa.RecordBatch | pa.Table | None:
        if explicit is not None:
            return explicit
        held = self._held.get(table)
        count = 0 if output is None else output.num_rows
        if isinstance(held, pa.Table):
            return held.slice(offset, count)
        if isinstance(held, _SourceCursor):
            return held.take(count)
        return None

    def _feed(
        self,
        table: str,
        output: pa.RecordBatch | pa.Table,
        source: pa.RecordBatch | pa.Table | None,
    ) -> None:
        if self._report is not None:
            raise ValueError("the validation session is finished; open a new one")
        started = time.perf_counter()
        span = RowSpan(self._rows.get(table, 0), output, source)
        for fold, paired in zip(self._folds, self._fold_paired, strict=True):
            if table in paired and table in self._paired_fed:
                continue  # `observe_pair` feeds these
            fold.add(table, span)
        self._rows[table] = span.offset + output.num_rows
        self._elapsed += time.perf_counter() - started

    def _complete_table(self, table: str) -> None:
        if table in self._complete:
            return
        self._complete.add(table)
        held = self._held.get(table)
        if isinstance(held, pa.Table) and table in self._rows:
            # The rows are compared; keep the count for the pairing check, not the table.
            self._explicit_source_rows.setdefault(table, held.num_rows)
            del self._held[table]
        started = time.perf_counter()
        for fold in self._folds:
            fold.table_complete(table)
        self._elapsed += time.perf_counter() - started

    def finish(self) -> ValidationReport:
        """Complete every table, check source pairing and build the report. Idempotent."""
        if self._report is not None:
            return self._report
        started = time.perf_counter()
        for table in self._rows:
            self._complete_table(table)
        self._check_pairing()
        outcomes = [fold.finish() for fold in self._folds]
        self._elapsed += time.perf_counter() - started
        self._report = assemble_report(self._names, outcomes, self._elapsed * 1000.0)
        return self._report

    def _check_pairing(self) -> None:
        """A paired check needs as many source rows as published rows, table by table."""
        for table in self.paired_tables():
            published = self._rows.get(table)
            if published is None:
                continue
            held = self._held.get(table)
            source_rows = self._explicit_source_rows.get(table)
            if isinstance(held, _SourceCursor):
                if held.started and not held.exhausted():
                    raise _pairing_mismatch(table)
            elif source_rows is None and isinstance(held, pa.Table):
                source_rows = held.num_rows
            if source_rows is not None and source_rows != published:
                raise _pairing_mismatch(table)
            if table in self._paired_fed and self._pair_rows.get(table, 0) != published:
                raise _pairing_mismatch(table)


# The config keys that decide what a run's checks judge: the entries, the table list a default
# leak scope reads, the relationships the FK checks read, and the quarantine setting that lifts the
# finding cap. A plan carries exactly these, and a session owns a run only when they match.
_JUDGEMENT_KEYS = ("validators", "tables", "relationships", "quarantine")


def judging_config(config: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """The part of ``config`` that decides what its validators judge, or None when it has none.

    The values are shared, not copied: pass an already-frozen config (a plan's captured inputs) to
    get a snapshot no caller can edit.
    """
    if not config or not config.get("validators"):
        return None
    return MappingProxyType({k: config[k] for k in _JUDGEMENT_KEYS if config.get(k)})


def _fingerprint(config: Mapping[str, Any]) -> bytes | None:
    """The type-preserving canonical bytes of the judgement keys (``[1]`` and ``[1.0]`` differ)."""
    from decoy_engine._canonical import CanonicalJsonError, canonical_json_bytes

    projected = judging_config(config)
    if projected is None:
        return None
    try:
        return canonical_json_bytes(dict(projected))
    except CanonicalJsonError:
        return None


def _require_owner(owner: str) -> None:
    if not owner:
        raise ValueError("an owner token is required to defer or judge a table outside the session")
