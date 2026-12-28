"""The progress collector: a ``ProgressSink`` that keeps typed per-table counters.

It reads only phase names, statuses, approved table names, row counts and seconds from events,
never an error message or a value. ``snapshot()`` returns the ``CollectedFacts`` that
``project_tables`` consumes. ``on_event`` never raises: a run must not change because a record of
it is being kept.
"""

from __future__ import annotations

from decoy_engine.progress import SINK_LOCK, PhaseEvent, ProgressEvent, RateSample, RouteEvent
from decoy_engine.reasons import Phase, approve_name
from decoy_engine.run_result._project import CollectedFacts

# Only these phases change per-table facts. ``resolve`` ran no table (its failure must read as
# every table not run) and ``publish`` is delivery's fact, so both are timing only.
_TABLE_WORK = frozenset({Phase.MASK.value, Phase.GENERATE.value})
_PHASES = frozenset(p.value for p in Phase)
# These two routes emit one mask phase per table. Every other route (full frame, and the mixed
# route when it falls back to the full-frame lane) runs one whole-run mask phase, so a table-less
# error there means the run's mask step failed as a whole.
_PER_TABLE_ROUTES = frozenset({"sequential", "out_of_core"})


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _seconds(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value >= 0 else None


class RunResultCollector:
    """Counts what the progress stream says each table did. Thread safe: the channel calls the
    sink on whichever thread emits.

    A dropped stream emits from a finalizer, which can run inside a locked block of this object. So
    each change is one step: a set, a dict or a list takes one entry. `snapshot` copies them, and adds up after the lock."""

    def __init__(self) -> None:
        self._changes = (
            0  # events counted, so that `snapshot` sees one that fell between its copies
        )
        self._started: set[str] = set()
        self._finished: dict[str, int | None] = {}
        self._errored: set[str] = set()
        self._rate_rows: dict[str, int] = {}
        self._aggregate_error = False
        self._per_table_route = False
        # `(phase, table, seconds)` of each timed event; the table is None when it did no table work.
        self._timed: list[tuple[str, str | None, float]] = []

    def on_event(self, event: ProgressEvent) -> None:
        try:
            if isinstance(event, PhaseEvent):
                self._phase(event)
            elif isinstance(event, RateSample):
                self._rate(event)
            elif isinstance(event, RouteEvent):
                route = event.route
                with SINK_LOCK:
                    self._changes += 1
                    self._per_table_route = route in _PER_TABLE_ROUTES
        except Exception:
            # Counted as nothing. Every event field is read before the lock is taken, so a bad
            # event is dropped before any counter changes.
            return

    def _phase(self, event: PhaseEvent) -> None:
        name, status, raw_table = event.name, event.status, event.table
        name = name if name in _PHASES else Phase.UNKNOWN.value
        table = None if raw_table is None else approve_name(raw_table)
        if raw_table is not None and table is None:
            return
        rows_out, seconds = _count(event.rows_out), _seconds(event.elapsed_s)
        work = name in _TABLE_WORK
        with SINK_LOCK:
            self._changes += 1
            if status != "start" and seconds is not None:
                self._timed.append((name, table if work else None, seconds))
            if not work:
                return
            if table is None:
                # A whole-run mask phase spans every table: its rows are never split across them.
                # On a per-table route a table-less error is a table whose name was refused, so it
                # marks no table.
                if status == "error" and not self._per_table_route:
                    self._aggregate_error = True
                return
            if status == "start":
                self._started.add(table)
                return
            if status == "finish":
                self._finished[table] = rows_out
            else:
                self._errored.add(table)

    def _rate(self, event: RateSample) -> None:
        table = approve_name(event.table)
        rows_done, final = _count(event.rows_done), event.final is True
        if table is None or rows_done is None:
            return
        with SINK_LOCK:
            self._changes += 1
            if final:
                self._rate_rows[table] = rows_done
            else:
                self._started.add(table)

    def snapshot(self) -> CollectedFacts:
        with SINK_LOCK:
            while True:  # again when a dropped stream reported its end between two copies
                before = self._changes
                timed = self._timed.copy()
                started, errored = frozenset(self._started), frozenset(self._errored)
                finished, rate_rows = self._finished.copy(), self._rate_rows.copy()
                aggregate_error = self._aggregate_error
                if self._changes == before:
                    break
        phases: dict[str, float] = {}
        elapsed: dict[str, float] = {}
        for name, table, seconds in timed:
            phases[name] = phases.get(name, 0.0) + seconds
            if table is not None:
                elapsed[table] = elapsed.get(table, 0.0) + seconds
        return CollectedFacts(
            started=started,
            finished=finished,
            errored=errored,
            rate_rows=rate_rows,
            elapsed=elapsed,
            aggregate_error=aggregate_error,
            phases=tuple(phases.items()),
        )
