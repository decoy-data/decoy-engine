"""The write proxy: a sink that tells the run's validation session what it publishes.

A route that streams its output never holds a resident table, so the validators watch the write
boundary instead. ``observe_sink`` wraps a sink in one of two narrow shapes that keep the inner
sink's capabilities exactly:

* write, commit and abort only (a legacy whole-table sink): no ``write_batches`` appears, so the
  four-member ``TransactionalSink`` protocol still fails for it.
* all four members: ``write_batches`` is observed batch by batch as it streams.

Only ``write`` and ``write_batches`` add observations. ``commit`` and ``abort`` forward and
nothing else: the commit policy (finish the session, then the post-scan gate, then the inner
commit) lives in ``observed_commit``. Any other attribute the inner sink has, such as
``staged_components``, ``publication_evidence`` or ``bounded_write_batches``, is reached through
``__getattr__`` and never invented.

A plain callable is returned as it is: it receives no table until the run has been judged
(``deliver_resident_outputs``), so there is nothing to observe.

Pattern: the proxy pattern (Gamma et al.), the write-side twin of Spark's committer wrapping.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    import pyarrow as pa

    from decoy_engine.reasons import ReasonCode
    from decoy_engine.validators._session import ValidationSession

__all__ = ["job_has_checks", "observe_sink", "resident_route_reason"]

_WHOLE_TABLE = ("write", "commit", "abort")


class _ObservedSink:
    """write, commit and abort, with ``write`` observed."""

    __slots__ = ("_inner", "_session")

    def __init__(self, inner: Any, session: ValidationSession) -> None:
        object.__setattr__(self, "_inner", inner)
        object.__setattr__(self, "_session", session)

    @property
    def inner_sink(self) -> Any:
        """The sink this proxy wraps: what sink-kind questions are answered on."""
        return self._inner

    def write(self, table: str, data: pa.Table) -> None:
        self._session.observe_written(table, data)
        self._inner.write(table, data)
        if (done := getattr(self._session, "observe_written_done", None)) is not None:
            done(table)

    def commit(self) -> object:
        return self._inner.commit()

    def abort(self) -> None:
        self._inner.abort()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") or name in _ObservedSink.__slots__:
            raise AttributeError(name)
        return getattr(self._inner, name)


class _ObservedStreamingSink(_ObservedSink):
    """The four-member shape: ``write_batches`` is observed as the stream is consumed."""

    __slots__ = ()

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self._inner.write_batches(table, self._watched(table, batches), schema=schema)
        self._session.observe_written_end(table, schema)

    def _watched(self, table: str, batches: Iterable[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
        for batch in batches:
            self._session.observe_published(table, batch)
            yield batch
        if (done := getattr(self._session, "observe_written_exhausted", None)) is not None:
            done(table)


def observe_sink(sink: Any, session: ValidationSession | None) -> Any:
    """``sink`` wrapped so its writes reach ``session``; ``sink`` itself when nothing applies.

    Nothing applies without a session, for no sink, for a plain callable, or for a sink that is
    already one of these proxies for the same session.
    """
    if session is None or sink is None:
        return sink
    if isinstance(sink, _ObservedSink) and sink._session is session:
        return sink
    if not all(callable(getattr(sink, name, None)) for name in _WHOLE_TABLE):
        return sink
    if callable(getattr(sink, "write_batches", None)):
        return _ObservedStreamingSink(sink, session)
    return _ObservedSink(sink, session)


def job_has_checks(config: Mapping[str, Any]) -> bool:
    """True when the job configures at least one validator (the public answer for a caller that
    must keep such a job whole, such as the chunked split)."""
    return bool(config.get("validators"))


def resident_route_reason(config: Mapping[str, Any], sink: object | None) -> ReasonCode | None:
    """Why a job with validators must stay on a resident route, or None.

    Two jobs cannot stream. Quarantine on the ``validation_fail`` trigger removes the rows a
    check rejects, which a written table cannot take back. A plain callable sink cannot take
    back a table it already received, so the run is judged first and the callable is handed the
    tables afterward. Everything else runs the route it would run without validators.
    """
    from decoy_engine import reasons

    if not config.get("validators"):
        return None
    quarantine = config.get("quarantine") or {}
    if quarantine.get("enabled") and "validation_fail" in (quarantine.get("triggers") or []):
        return reasons.route.QUARANTINE_ENABLED
    if (
        sink is not None
        and callable(sink)
        and not all(callable(getattr(sink, name, None)) for name in _WHOLE_TABLE)
    ):
        return reasons.route.VALIDATORS_NEED_TRANSACTIONAL_SINK
    return None
