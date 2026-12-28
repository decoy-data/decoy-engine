"""Exceptions -> reason records: the boundary between engine failures and consumers.

Pattern sources: RFC 9457 (stable identity separate from occurrence detail; never echo raw
error text) and the OpenTelemetry guidance that ``error.type`` should be a low-cardinality
identifier rather than the exception message. A consumer reads a :class:`ReasonRecord`, never an
exception's text, class name or ``.code`` attribute.

Trust model. An exception's ``.code`` is trusted only when the exception's class is one of the
engine families registered below *and* the code is registered in that family's namespace, or,
when it is not, the code is a :class:`decoy_engine.reasons.ReasonCode` registry symbol registered in its own
namespace (a family error re-wrapping another family's refusal). Character shape is not trust:
an exception raised by a parser or a user callback can carry a data-derived ``code`` that is
still lowercase and underscores, and a third-party class can copy an engine code string.
Everything else becomes ``decoy.unexpected_error``; the original exception is untouched and keeps
propagating for direct callers.

This module is the adapter, so it may import the engine's error families; ``decoy_engine.reasons``
itself stays a leaf (it imports none of them).
"""

from __future__ import annotations

import errno
import sys
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from decoy_engine import reasons
from decoy_engine._capacity.adapter_tables import (
    _CODED,
    _FIXED,
    _IDENTIFIED,
    resolve_coded_identity,
)
from decoy_engine._capacity.adapter_tables import FILE_ACCESS_FIXED as FILE_ACCESS_FIXED
from decoy_engine._safe_text._name import approve_name
from decoy_engine.reasons import Operation, Phase, ReasonCode, ReasonContext, ReasonRecord
from decoy_engine.reasons._record import approve_ref

_CAPACITY_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT})
_PUBLICATION_OPERATIONS = frozenset(
    {Operation.STAGE, Operation.WRITE, Operation.CLOSE, Operation.COMMIT, Operation.SIDECAR}
)
_INTERRUPTS = (KeyboardInterrupt, SystemExit, GeneratorExit)


@lru_cache(maxsize=1)
def _families() -> tuple[dict[type, str], dict[type, ReasonCode]]:
    """Resolve the tables to class objects once; classes are the trust anchor, not strings."""
    import importlib

    coded: dict[type, str] = {}
    for module, name, namespace in _CODED:
        coded[getattr(importlib.import_module(module), name)] = namespace
    fixed: dict[type, ReasonCode] = {}
    for module, name, reason in _FIXED:
        fixed[getattr(importlib.import_module(module), name)] = reason
    return coded, fixed


def _loaded_identified() -> frozenset[type]:
    """The identified families whose module this process has already imported (imports nothing)."""
    return frozenset(
        cls
        for module, name in _IDENTIFIED
        if (cls := getattr(sys.modules.get(module), name, None)) is not None
    )


def _loaded_families() -> tuple[dict[type, str], dict[type, ReasonCode]]:
    """The same tables, limited to modules this process has already imported.

    An exception instance's class lives in a module that is already imported, so a classifier
    never needs to import one. Importing here ran the whole `quality.dp` stack (opendp, scikit-learn,
    scipy's OpenBLAS) at failure time, which is when a memory-capped child has no address space left
    to initialise it and spins instead of reporting the failure.
    """
    coded: dict[type, str] = {}
    for module, name, namespace in _CODED:
        cls = getattr(sys.modules.get(module), name, None)
        if cls is not None:
            coded[cls] = namespace
    fixed: dict[type, ReasonCode] = {}
    for module, name, reason in _FIXED:
        cls = getattr(sys.modules.get(module), name, None)
        if cls is not None:
            fixed[cls] = reason
    return coded, fixed


def registered_family_names() -> frozenset[str]:
    """The class name of every trusted family, read from the tables without importing any module."""
    return frozenset(
        [name for _module, name, _ in (*_CODED, *_FIXED)] + [name for _module, name in _IDENTIFIED]
    )


def loaded_families() -> frozenset[type]:
    """The trusted families whose module this process has already imported.

    Enough for `isinstance` on a live exception, whose class is always in an imported module,
    and safe on a failure path because it imports nothing.
    """
    coded, fixed = _loaded_families()
    return frozenset(coded) | frozenset(fixed) | _loaded_identified()


def registered_families() -> frozenset[type]:
    """Every exception class the adapter trusts (coded or fixed), for completeness tests."""
    import importlib

    coded, fixed = _families()
    identified = frozenset(
        getattr(importlib.import_module(module), name) for module, name in _IDENTIFIED
    )
    return frozenset(coded) | frozenset(fixed) | identified


def _first_in_mro(exc: BaseException, table: dict[type, Any]) -> Any:
    for cls in type(exc).__mro__:
        if cls in table:
            return table[cls]
    return None


def is_capacity_oserror(exc: BaseException) -> bool:
    """True for an OSError whose errno is ENOSPC or EDQUOT; the cause chain is not walked."""
    return isinstance(exc, OSError) and exc.errno in _CAPACITY_ERRNOS


def _capacity_evidence(exc: BaseException) -> bool:
    """Typed ENOSPC/EDQUOT on the exception or its direct cause; a generic OSError is not."""
    return any(is_capacity_oserror(c) for c in (exc, getattr(exc, "__cause__", None)) if c)


def _record(
    reason: tuple[str, str] | ReasonCode,
    phase: Phase,
    context: ReasonContext | None,
) -> ReasonRecord:
    return ReasonRecord.for_reason(reason, phase=phase, context=context)


# The record for a memory failure while classifying; phase and context are dropped on purpose.
_OUT_OF_MEMORY = ReasonRecord.for_reason(reasons.decoy.PROCESS_OUT_OF_MEMORY)


def reason_from_exception(
    exc: BaseException,
    *,
    phase: Phase = Phase.UNKNOWN,
    context: ReasonContext | None = None,
) -> ReasonRecord:
    """The reason record for ``exc`` at the operation boundary ``phase``.

    Never raises, never reads the exception message, class name, ``__cause__`` text or a
    ``.code`` of an unregistered class, and leaves ``exc`` untouched. ``phase`` and ``context``
    come from the operation that caught the failure, never from the exception.
    """
    try:
        known = _lookup_captured(exc)
        if known is not None:
            # The engine already observed this exception at its boundary, with evidence a caller
            # holding only the exception cannot reconstruct (phase, publication and cleanup).
            return known if context is None else known.with_context(context)
        return _classify(exc, phase, context)
    except MemoryError:
        return _OUT_OF_MEMORY  # built at import: this handler allocates nothing
    except Exception:
        return _record(reasons.decoy.UNEXPECTED_ERROR, phase, context)


def _classify(exc: BaseException, phase: Phase, context: ReasonContext | None) -> ReasonRecord:
    if isinstance(exc, _INTERRUPTS):
        return _record(reasons.decoy.RUN_CANCELLED, phase, context)
    publishing = phase is Phase.PUBLISH or (
        context is not None and context.operation in _PUBLICATION_OPERATIONS
    )
    if publishing and _capacity_evidence(exc):
        return _record(reasons.decoy.STORAGE_CAPACITY_EXHAUSTED, phase, context)
    if any(cls in _loaded_identified() for cls in type(exc).__mro__):
        return _record(_identified_reason(exc), phase, context)
    coded, fixed = _loaded_families()
    namespace = _first_in_mro(exc, coded)
    if namespace is not None:
        # One rule with the exception constructor: an explicitly tagged registry symbol keeps its
        # namespace, a plain string resolves in the family's namespace.
        found = resolve_coded_identity(namespace, _read_code(exc))
        if found is not None:
            return _record(found, phase, context)
        return _record(reasons.decoy.UNREGISTERED_REASON, phase, context)
    identity = _first_in_mro(exc, fixed)
    if identity is not None:
        return _record(identity, phase, context)
    if publishing and isinstance(exc, OSError):
        return _record(reasons.decoy.PUBLICATION_FAILED, phase, context)
    return _record(reasons.decoy.UNEXPECTED_ERROR, phase, context)


def carries_registered_code(exc: BaseException) -> bool:
    """True when `exc` is a coded engine failure whose code the registry knows: a family from
    the coded table, not one of the fixed-meaning classes (an uncoded `ConfigError`, a connector
    `PermanentError`), whose text a caller must not trust. Imports nothing."""
    coded, _ = _loaded_families()
    if _first_in_mro(exc, coded) is None:
        return False
    return _classify(exc, Phase.UNKNOWN, None).code not in {
        reasons.decoy.UNREGISTERED_REASON,
        reasons.decoy.UNEXPECTED_ERROR,
    }


def _identified_reason(exc: BaseException) -> ReasonCode:
    """The exception's own registered identity, or ``decoy.unregistered_reason`` when it has none."""
    try:
        identity = exc.identity  # type: ignore[attr-defined]
    except MemoryError:
        raise
    except Exception:
        return reasons.decoy.UNREGISTERED_REASON
    if isinstance(identity, ReasonCode) and reasons.find(identity.namespace, identity) is not None:
        return identity
    return reasons.decoy.UNREGISTERED_REASON


def _read_code(exc: BaseException) -> str | None:
    """The exception's ``.code`` if reading it is safe and it is a string; else ``None``."""
    try:
        code = exc.code  # type: ignore[attr-defined]
    except MemoryError:
        raise
    except Exception:
        return None
    return code if isinstance(code, str) else None


# -- verification reports ------------------------------------------------------------------------


def _count_of(report: Any, name: str) -> int:
    value = report.get(name) if isinstance(report, Mapping) else getattr(report, name, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def report_unavailable(report: Any) -> bool:
    """Whether a verification report says its check could not complete: the whole pass failed
    (``pass_failed_with`` set; its text is never read) or a per-check error was counted."""
    failed_with = (
        report.get("pass_failed_with")
        if isinstance(report, Mapping)
        else getattr(report, "pass_failed_with", None)
    )
    return failed_with is not None or _count_of(report, "error_count") > 0


def reasons_from_report(report: Any, *, enforcing: bool = False) -> tuple[ReasonRecord, ...]:
    """The reasons a verification report supports, without serializing the report.

    Reads only the counters (``fail_count``, ``error_count``) and whether the whole pass failed
    (``pass_failed_with`` set; its text, an exception type name, is never copied). A verifier that
    could not complete (infrastructure failure or per-check errors) takes precedence over its
    findings and is listed first; findings are ``findings_reported`` when the check only reports,
    and ``verification_failed`` when ``enforcing`` made the negative verdict binding.
    A clean report yields no reasons. Accepts the `PostMaskReport` object or its dict form."""
    errors = _count_of(report, "error_count")
    findings = _count_of(report, "fail_count")
    out: list[ReasonRecord] = []
    if report_unavailable(report):
        out.append(
            ReasonRecord.for_reason(
                reasons.decoy.VERIFICATION_UNAVAILABLE,
                phase=Phase.VERIFY,
                context=ReasonContext.build(operation=Operation.VERIFY, counts={"errors": errors}),
            )
        )
    if findings > 0:
        out.append(
            ReasonRecord.for_reason(
                reasons.decoy.VERIFICATION_FAILED if enforcing else reasons.decoy.FINDINGS_REPORTED,
                phase=Phase.VERIFY,
                context=ReasonContext.build(
                    operation=Operation.VERIFY, counts={"findings": findings}
                ),
            )
        )
    return tuple(out)


# -- first-failure capture ---------------------------------------------------------------------

_MAX_SECONDARY = 4
# The record captured for an exception rides on the exception itself. Builtin exceptions cannot be
# weakly referenced, and a strong cache would keep a failed run's traceback frames (and the row data
# in their locals) alive. An exception that refuses the attribute simply is not remembered.
_ATTR = "_decoy_reason_record"
_TOKEN = object()
_local = threading.local()


class _Captured:
    """A record this module captured. Only ``capture_failure`` mints one: the slot holding the
    module-private token cannot be filled by data that merely sits on an exception, so a
    ``ReasonRecord`` (or a lookalike) attached by foreign code is never trusted as a capture."""

    __slots__ = ("_record", "_token")

    def __init__(self, token: object, record: ReasonRecord) -> None:
        if token is not _TOKEN or type(record) is not ReasonRecord:
            raise TypeError("captured failures are created by capture_failure only")
        self._token = token
        self._record = record

    def __reduce__(self) -> tuple[Any, ...]:
        return (type(None), ())  # a copied or pickled exception drops the capture


@dataclass
class FailureScope:
    """The failure state of one run: the first causal failure plus bounded secondary ones.

    Owned by the run, not by a progress sink, so it exists with no sink bound. A nested or a
    successive run gets its own scope and never sees this one's state.
    """

    first: ReasonRecord | None = None
    secondary: list[ReasonRecord] = field(default_factory=list)
    _first_exc: BaseException | None = field(default=None, repr=False)

    def capture(
        self,
        exc: BaseException,
        *,
        phase: Phase = Phase.UNKNOWN,
        context: ReasonContext | None = None,
        secondary: bool = False,
        reason: ReasonCode | None = None,
    ) -> ReasonRecord:
        """Record ``exc`` and return the record to report for the run.

        ``reason`` names the registry reason when the operation boundary, not the exception,
        decides it (a sidecar failing after the tables committed is ``publication_partial``).

        The first causal failure stays primary. A later failure (a cleanup that also failed, an
        outer scope seeing the same exception again) never replaces it: the same exception reuses
        its record, a different one is kept as bounded secondary state.
        """
        known = _lookup_captured(exc)
        if known is not None:
            record = known if context is None else known.with_context(context)
            if self.first is None:
                self.first, self._first_exc = record, exc
            return self.first
        record = (
            ReasonRecord.for_reason(reason, phase=phase, context=context)
            if reason is not None
            else reason_from_exception(exc, phase=phase, context=context)
        )
        _remember(exc, record)
        if self.first is None and not secondary:
            self.first, self._first_exc = record, exc
            return record
        if len(self.secondary) < _MAX_SECONDARY:
            self.secondary.append(record)
        return self.first or record


def _lookup_captured(exc: BaseException) -> ReasonRecord | None:
    try:
        held = exc.__dict__.get(_ATTR)
        if type(held) is not _Captured or held._token is not _TOKEN:
            return None
        record = held._record
        record.validate()
    except MemoryError:
        raise
    except Exception:  # a hostile or slotted exception is simply not remembered
        return None
    return record


def _remember(exc: BaseException, record: ReasonRecord) -> None:
    try:
        exc.__dict__[_ATTR] = _Captured(_TOKEN, record)
    except MemoryError:
        raise
    except Exception:
        pass


def captured_record(exc: BaseException) -> ReasonRecord | None:
    """The record this module captured or tagged on ``exc``, else ``None``. A copied exception
    loses its capture (``_Captured`` drops it); a family reducer reads it here to carry it."""
    return _lookup_captured(exc)


def restore_capture(exc: BaseException, record: object) -> None:
    """Put a record read by `captured_record` back on a rebuilt copy. Anything that is not a valid
    ``ReasonRecord`` is ignored, so a crafted pickle cannot plant a lookalike."""
    if type(record) is not ReasonRecord:
        return
    try:
        record.validate()
    except (ValueError, TypeError, AttributeError, LookupError):
        # `validate` raises ValueError; a forged field can also fail a comparison or a lookup.
        return
    _remember(exc, record)


def tag_exception(
    exc: BaseException,
    reason: ReasonCode,
    *,
    phase: Phase,
    context: ReasonContext | None = None,
) -> BaseException:
    """Name the registry reason of ``exc`` at its raise site and return ``exc``.

    For a raise whose exception type is a pinned public contract (an exact ``ConfigError``) and
    so cannot carry its identity as a subclass. The record rides the same capability channel as
    a boundary capture, so ``reason_from_exception`` and every scope return it; the message is
    never read. ``phase`` is the operation boundary the raise belongs to; ``context`` is the
    closed, value-free context the record carries (counts only for a capacity refusal).
    """
    _remember(exc, ReasonRecord.for_reason(reason, phase=phase, context=context))
    return exc


def locate_failure(exc: BaseException, table: object, column: object) -> None:
    """Name the table and column of a failure that a value caused.

    Sets `exc.table` and `exc.column` and puts `table.column` on the reason record as
    `context.object_ref`, the field a caller that shows only the reason can read. A name that
    fails `approve_name` is left out; no cell and no path reaches either.
    """
    named: Any = exc
    named.table, named.column = approve_name(table), approve_name(column)
    context = None
    if named.table is not None and named.column is not None:
        ref = approve_ref(f"{named.table}.{named.column}")
        context = ReasonContext.build(object_ref=ref)
    restore_capture(exc, reason_from_exception(exc, phase=Phase.MASK, context=context))


def _stack() -> list[FailureScope]:
    stack: list[FailureScope] | None = getattr(_local, "stack", None)
    if stack is None:
        stack = _local.stack = []
    return stack


@contextmanager
def failure_scope() -> Iterator[FailureScope]:
    """Open this run's failure scope; the innermost open scope receives captures."""
    scope = FailureScope()
    stack = _stack()
    stack.append(scope)
    try:
        yield scope
    finally:
        stack.pop()


def current_failure_scope() -> FailureScope | None:
    stack = _stack()
    return stack[-1] if stack else None


def capture_failure(
    exc: BaseException,
    *,
    phase: Phase = Phase.UNKNOWN,
    context: ReasonContext | None = None,
    secondary: bool = False,
    reason: ReasonCode | None = None,
) -> ReasonRecord:
    """Record ``exc`` in the innermost open scope, or classify it standalone when none is open."""
    scope = current_failure_scope()
    if scope is not None:
        return scope.capture(exc, phase=phase, context=context, secondary=secondary, reason=reason)
    # No scope open: the record is still remembered per exception, so an outer observer reuses it.
    known = _lookup_captured(exc)
    if known is not None:
        return known if context is None else known.with_context(context)
    record = (
        ReasonRecord.for_reason(reason, phase=phase, context=context)
        if reason is not None
        else reason_from_exception(exc, phase=phase, context=context)
    )
    _remember(exc, record)
    return record


def amend_failure(exc: BaseException, context: ReasonContext) -> ReasonRecord | None:
    """Merge ``context`` into the record already captured for ``exc`` (the first failure keeps
    its identity; later evidence, such as how cleanup ended, is added). ``None`` if never captured."""
    known = _lookup_captured(exc)
    if known is None:
        return None
    merged = known.with_context(context)
    _remember(exc, merged)
    scope = current_failure_scope()
    if scope is not None and scope._first_exc is exc:
        scope.first = merged
    return merged


__all__ = [
    "FailureScope",
    "amend_failure",
    "capture_failure",
    "current_failure_scope",
    "failure_scope",
    "is_capacity_oserror",
    "reason_from_exception",
    "reasons_from_report",
    "registered_families",
]
