"""
Pluggable runtime context for engine execution.

The engine accepts an ExecutionContext from its caller (CLI or platform)
to receive a logger. This lets the CLI surface logs
through Rich and the platform surface them through structured logging to
a database -- without the engine knowing which.

Status: the Protocol and ExecutionContext class are published and stable.
Both Masker and DataGenerator accept an optional ``ctx`` parameter and
extract ``ctx.logger`` and key-resolver callbacks
(``derive_key``, ``pipeline_derive_key``) from it. They do not propagate
the full context to every internal subsystem; the graph runner uses
ExecutionContext end-to-end while the legacy Masker and DataGenerator
paths use it partially.
"""

import logging
from collections.abc import Callable
from typing import Any, Literal, Protocol, runtime_checkable

from decoy_engine._opaque import OpaqueBox

_LOG = logging.getLogger(__name__)


@runtime_checkable
class Logger(Protocol):
    """Logger surface the engine expects from its caller.

    A stdlib logging.Logger satisfies this protocol directly. The CLI
    provides a Rich-backed implementation; the platform provides a
    structured DB-backed one.

    Structured events (step boundaries, lineage, throughput samples) are an *optional* surface -- see ``StructuredEvents``
    below. The engine reaches them via the ``emit_step`` / ``emit_lineage``
    / etc. helpers in this module, which no-op gracefully when the active
    logger doesn't implement them. Keeping that surface off of the
    runtime_checkable ``Logger`` Protocol means a bare stdlib logger
    (without the structured methods) still satisfies ``isinstance(.,
    Logger)`` -- engine fallback paths don't need to be wrapped.
    """

    def debug(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def info(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def warning(self, msg: str, *args: Any, **kwargs: Any) -> None: ...
    def error(self, msg: str, *args: Any, **kwargs: Any) -> None: ...


class StructuredEvents(Protocol):
    """Optional structured-event surface on top of ``Logger``.

    Implementations that want the platform's reporting UI to render a
    step timeline, throughput chart or lineage view expose these methods. The platform's ``JobLogger``
    implements all of them and persists into the companion job_* tables
    (see LOGGING_GUIDE.md §4f). Implementations that only need
    narrative output (stdlib, RichLogger in --quiet mode, tests) can
    skip them entirely -- the ``emit_*`` helpers below are no-ops in
    that case.

    Not ``@runtime_checkable``: an ``isinstance(..., StructuredEvents)``
    test would conflict with stdlib loggers (which don't have any of
    these methods) and force engine code to wrap every fallback logger.
    Use the module-level ``emit_*`` helpers for safe dispatch instead.
    """

    def step(
        self,
        name: str,
        *,
        status: str = "running",
        rows_in: int | None = None,
        rows_out: int | None = None,
        error_class: str | None = None,
        error_msg: str | None = None,
    ) -> None: ...
    def lineage(
        self,
        kind: Literal["source", "transform", "output"],
        label: str,
        type_: str,
    ) -> None: ...
    def throughput_sample(self, rows_per_sec: float) -> None: ...


# -- safe emit helpers ---------------------------------------------------------
# Each helper looks up the named method on the logger and calls it if
# present. The engine uses these instead of direct method calls so a
# bare stdlib logger (the common ctx-omitted fallback) doesn't raise
# AttributeError when the engine emits step / lineage / etc. A logger
# implementing ``StructuredEvents`` receives the call; everything else
# silently no-ops. Exceptions inside the structured method itself are
# swallowed -- a JobLogger DB hiccup mid-run mustn't take the engine
# down. Narrative logging (info/warning/error) is the source of truth.


def _dispatch_sink(logger: Logger | None, method: str, *args: Any, **kwargs: Any) -> None:
    """Call ``logger.<method>(*args, **kwargs)`` if the logger has it; never raise.

    The one place that probes for a structured method and catches its failure. The catch is the
    observation boundary: a logger that raises must not fail a run. Only the exception class
    name is logged, at DEBUG, because the message can carry data. A sink that rejects the call
    with ``TypeError`` is called once, not retried.
    """
    if logger is None:
        return
    try:
        fn = getattr(logger, method, None)
        if fn is None:
            return
        fn(*args, **kwargs)
    except Exception as exc:
        # The diagnostic must not escape either: a broken log handler is the same boundary.
        try:
            _LOG.debug("structured sink %s() raised %s", method, type(exc).__name__)
        except Exception:
            pass


def emit_step(
    logger: Logger | None,
    name: str,
    *,
    status: str = "running",
    rows_in: int | None = None,
    rows_out: int | None = None,
    error_class: str | None = None,
    error_msg: str | None = None,
) -> None:
    """Mark a step boundary: ``start`` / ``finish`` / ``error``.

    ``rows_in`` and ``rows_out`` are populated at ``finish`` when known.

    On ``status='error'`` callers can pass ``error_class`` (the Python
    exception type name) and ``error_msg`` (a safe summary such as the type
    name; never ``str(exc)``, which can echo data) so the
    JobLogger can format the spec ERROR line tail per LOGGING_GUIDE
    §4c (``request_id=`` + ``error_class=``). The
    JobLogger also persists ``error_class`` to the JobStep companion
    row so the reporting UI can group errors by exception type without
    re-parsing the log tail.
    """
    _dispatch_sink(
        logger,
        "step",
        name,
        status=status,
        rows_in=rows_in,
        rows_out=rows_out,
        error_class=error_class,
        error_msg=error_msg,
    )


def emit_lineage(
    logger: Logger | None,
    kind: Literal["source", "transform", "output"],
    label: str,
    type_: str,
) -> None:
    """Record a node in the source -> transform -> output graph."""
    _dispatch_sink(logger, "lineage", kind, label, type_)


def emit_throughput_sample(logger: Logger | None, rows_per_sec: float) -> None:
    """Tick a rows/sec sample for the throughput chart (~1 Hz)."""
    _dispatch_sink(logger, "throughput_sample", rows_per_sec)


class ExecutionContext:
    """Caller-provided runtime context for engine execution.

    Construct one in the CLI or platform layer and pass it to engine
    entry points. The engine treats every field as optional and falls
    back to defaults when not supplied.
    """

    def __init__(
        self,
        logger: Logger | None = None,
        derive_key: Callable[[str], bytes] | None = None,
        pipeline_derive_key: Callable[[str], bytes] | None = None,
        instance_default_locale: str | None = None,
    ) -> None:
        self.logger = logger
        # -- two key resolvers, by design --
        #
        # `derive_key(info)` is the **mask** resolver. Caller pre-binds the
        # tenant master instance key (and only the master). Same input row +
        # same column always maps to the same masked bytes across pipelines,
        # which is what gives mask its cross-pipeline FK-stability property.
        # Mask is always deterministic at the instance level; pipeline keys
        # do *not* affect mask output.
        #
        # `pipeline_derive_key(info)` is the **generate** resolver. Caller
        # pre-binds master + pipeline-specific label. When None, generate
        # falls back to seed-based RNG (random across runs) -- the policy
        # surface in front of this resolver decides whether a label exists
        # for the current pipeline (admin modes A/B/C in the platform).
        #
        # Engine ops pick the right resolver for their semantics: mask uses
        # `derive_key`, generate uses `pipeline_derive_key`.
        self.derive_key = derive_key
        self.pipeline_derive_key = pipeline_derive_key

        # Instance-wide default Faker locale. Platform reads
        # AppSettings.default_faker_locale + passes it in here so the
        # engine can fall back to the operator's chosen locale when a
        # per-column locale isn't set. None means "engine library
        # default" (en_US in Faker), preserving the legacy behavior
        # for callers that don't supply this.
        self.instance_default_locale = instance_default_locale


# -- helpers callers (CLI, platform) can use to build a derive_key resolver --


def _hkdf_sha256(master: bytes, info: str, length: int = 32) -> bytes:
    """HKDF-SHA256(master, info) -> `length` bytes.

    S21 Q11 fix (2026-05-30): routes through the canonical RFC 5869
    implementation at `decoy_engine.determinism._hkdf.hkdf_sha256`. The
    previous local implementation was a one-round shortcut with a zero
    salt + a `length <= 32` guard; QA Q11 flagged it as a second,
    divergent HKDF implementation that would silently truncate at the
    wrong boundary if a future author passed `length=33`. The canonical
    version supports multi-round expansion up to `255 * 32` per the RFC
    and is the same byte stream for the existing `length <= 32` call
    sites (verified by reference-vector unit tests in
    `tests/unit/test_hkdf.py`).
    """
    try:
        from decoy_engine.determinism._hkdf import hkdf_sha256

        return hkdf_sha256(
            ikm=master,
            salt=b"\x00" * 32,
            info=info.encode("utf-8"),
            length=length,
        )
    except BaseException:
        del master
        raise


def make_key_resolver(
    master: bytes,
    pipeline_label: str,
) -> Callable[[str], bytes]:
    """Build the closure assigned to ``ExecutionContext.derive_key``.

    Pre-binds master + pipeline_label so the engine just asks for
    column-scoped subkeys via labels like ``"col:email"``. Same master +
    same pipeline_label always yields the same column subkeys, anywhere --
    that's the cross-instance recovery property.

    CLI passes a master key from ``--master-key``; platform's
    ``api/keys/make_resolver`` is structurally identical and produces the
    same bytes given the same inputs.
    """
    # No frame on a traceback keeps the master or the pipeline key: both are dropped or boxed
    # before anything can raise, and the closure holds only the box (`_opaque`).
    box = OpaqueBox(master)
    del master
    if not isinstance(box.open()[0], (bytes, bytearray)) or len(box.open()[0]) != 32:
        raise ValueError("master key must be 32 bytes")
    pipeline_key = OpaqueBox(_hkdf_sha256(box.open()[0], f"pipeline:{pipeline_label}"))

    def resolver(info: str) -> bytes:
        info.encode("utf-8")  # a malformed label fails here, before the key is unboxed
        return _hkdf_sha256(pipeline_key.open()[0], info)

    return resolver
