"""The one memory and storage failure rule, below `reasons` and `fileaccess`.

`reasons.refusal_boundary` applies `fresh_resource_failure` before any domain fallback, and the
isolated worker, the file-access guards and the profile readers share the same classifiers. The
module imports only the standard library. Other packages import the operations from the
`decoy_engine._safe_text` package interface, so nothing has to be registered at import time.
"""

from __future__ import annotations

import errno
import os
import re
from dataclasses import dataclass
from typing import Literal

_RESOURCE_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT, errno.ENOMEM})
_CHAIN_DEPTH = 16

# The one value-free text for a memory failure the engine recognises by wording. It matches the
# worker's `Wrapping \S+ failed` pattern, so a rebuilt error still classifies as out of memory.
MEMORY_TEXT = "Unknown error: Wrapping <value> failed"


def _is_typed_memory(exc: BaseException) -> bool:
    if isinstance(exc, MemoryError):
        return True
    if isinstance(exc, OSError) and exc.errno == errno.ENOMEM:
        return True
    return _is_duckdb_out_of_memory(exc)


def _is_duckdb_out_of_memory(exc: BaseException) -> bool:
    """DuckDB's OOM, recognised by its own class hierarchy so nothing is imported on the failure
    path (a capped worker has no headroom to load DuckDB). The native module raises
    `_duckdb.OutOfMemoryException`; the `duckdb` wrapper re-exports the same class, and either may
    be unloaded when it is raised. Pinned against duckdb 1.5.4, where `__module__` is `_duckdb`."""
    return any(
        cls.__name__ == "OutOfMemoryException"
        and cls.__module__.partition(".")[0] in ("duckdb", "_duckdb")
        for cls in type(exc).__mro__
    )


# The under-cap failure shapes fk_memory_probe documents evidence for: OpenSSL's EVP_MD_CTX copy
# (hashlib, masking the FK key) and Arrow's arrow-to-pandas value conversion raise their own error
# type under a hard cap instead of MemoryError, and glibc's per-thread TLS setup aborts the
# process outright. See fk_memory_probe.py for the reproduction evidence.
MEMORY_ERROR_MARKERS: tuple[str, ...] = (
    "not able to copy ctx",
    "digital envelope routines",
)
MEMORY_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Unknown error: Wrapping \S+ failed"),
)
GLIBC_TLS_OOM_MARKER = "cannot allocate memory for thread-local data"


# A commit that could not allocate: DuckDB raises it as a transaction error, not as its
# out-of-memory class. Read only for a caller that holds the DuckDB call (`failed_commit`),
# and anchored at the start, so no quoted name or value can carry it.
_DUCKDB_FAILED_ALLOCATION: re.Pattern[str] = re.compile(
    r"TransactionContext Error: Failed to commit: "
    r"(?:could not allocate block|failed to allocate data) of size [0-9.]+ [KMGT]?i?B"
)


def _is_transaction_error(exc: BaseException) -> bool:
    return any(
        cls.__name__ == "TransactionException"
        and cls.__module__.partition(".")[0] in ("duckdb", "_duckdb")
        for cls in type(exc).__mro__
    )


def _memory_text(message: str, *, conversion: bool = False) -> bool:
    """Whether `message` carries one of the documented memory-failure shapes. The one text test:
    `is_memory_failure` and `resurface_scrubbed` must never disagree on it.

    `conversion` is the stricter reading for an Arrow-to-pandas conversion: the whole message
    must be one of the patterns, because pandas can quote the text inside a longer error of its
    own, as an invalid period frequency. The OpenSSL markers are not read then."""
    if conversion:
        return any(pattern.fullmatch(message) for pattern in MEMORY_ERROR_PATTERNS)
    return any(marker in message for marker in MEMORY_ERROR_MARKERS) or any(
        pattern.search(message) for pattern in MEMORY_ERROR_PATTERNS
    )


def typed_memory_member(
    exc: BaseException, *, inherited_id: int | None = None
) -> BaseException | None:
    """The first typed memory error in `exc` or its `__cause__`/`__context__` links, else None.

    `inherited_id` is `id()` of the exception the caller was already handling when the operation
    began. Python attaches it as `__context__` to whatever the operation raises, so it says
    nothing about the operation: that implicit link is not followed. The same exception as an
    explicit `__cause__` (a `raise ... from`) still counts.

    Native code at the cap can surface exhaustion wrapped: an Arrow cancellation reaches Python
    as `KeyboardInterrupt` raised while a `MemoryError` was being handled. Only the TYPE of each
    link is read, never its message. Bounded and cycle-safe. The one chain walker."""
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending and len(seen) < _CHAIN_DEPTH:
        link = pending.pop()
        if id(link) in seen:
            continue
        seen.add(id(link))
        if _is_typed_memory(link):
            return link
        if link.__cause__ is not None:
            pending.append(link.__cause__)
        context = link.__context__
        if context is not None and id(context) != inherited_id:
            pending.append(context)
    return None


def is_memory_failure(
    exc: BaseException,
    *,
    conversion: bool = False,
    inherited_id: int | None = None,
    failed_commit: bool = False,
) -> bool:
    """True iff `exc` is one of the documented under-cap failure shapes.

    The isolated worker calls this to self-classify a caught exception as `oom_killed` (exits 0
    with a clean diagnostic) versus `crashed` (a genuine bug, reported as data in the result
    envelope but NOT hidden behind an OOM label). A typed memory error anywhere in the
    `__cause__`/`__context__` chain counts; a bare `KeyboardInterrupt` with no memory-typed link
    stays `crashed`. Imports nothing, so it is safe at the memory cap.

    `conversion` is the stricter reading for an Arrow-to-pandas conversion, see
    `is_conversion_memory_failure`. Both readings share this one copy of the exception text."""
    if typed_memory_member(exc, inherited_id=inherited_id) is not None:
        return True
    message = str(exc)
    if failed_commit and _is_transaction_error(exc) and _DUCKDB_FAILED_ALLOCATION.match(message):
        return True
    return _memory_text(message, conversion=conversion)


def is_conversion_memory_failure(exc: BaseException) -> bool:
    """True iff `exc` from an Arrow-to-pandas conversion is a memory failure: a typed memory
    error in its chain, or Arrow's own `Wrapping <cell> failed` text as the entire message. The
    OpenSSL markers are not read here: only hashlib raises them, and pandas can quote one (an
    invalid period frequency) in an ordinary conversion error."""
    return is_memory_failure(exc, conversion=True)


def passes_by_type(exc: Exception) -> bool:
    """Failures the caller classifies by TYPE keep their class under a strict policy: memory
    pressure, and a full disk or quota. Masking them as a read failure would break OOM
    handling and disk-quota reporting."""
    if _is_typed_memory(exc):
        return True
    return isinstance(exc, OSError) and exc.errno in _RESOURCE_ERRNOS


def resurface_scrubbed(exc: Exception) -> Exception | None:
    """A failure the engine recognises only by its TEXT (Arrow's `Wrapping <cell> failed`,
    OpenSSL's context copy), rebuilt as the same type around the fixed `MEMORY_TEXT`; None when
    `exc`'s own message is not such a failure or it cannot be rebuilt so that the predicate
    still matches.

    The library text is never reused: it can carry a cell value next to the marker (an Arrow
    conversion error that names the cell and also the OpenSSL marker), and no redaction of the
    original text can be proven to catch every shape. A typed memory error elsewhere in the
    chain does not make the outer message one."""
    message = str(exc)
    if not _memory_text(message):
        return None
    rebuilt = _fixed_text_rebuild(exc)
    return rebuilt if isinstance(rebuilt, Exception) else None


def resource_oserror_copy(exc: BaseException) -> OSError | None:
    """A full-disk, quota or out-of-memory `OSError` rebuilt from its errno alone (no filename),
    else None. The errno set and the rebuild stay private to this module."""
    if isinstance(exc, OSError) and exc.errno in _RESOURCE_ERRNOS:
        return _errno_rebuild(exc)
    return None


def _errno_rebuild(exc: OSError) -> OSError:
    """`exc` rebuilt from its errno alone: the canonical text and no filename."""
    code = exc.errno or 0
    try:
        return type(exc)(code, os.strerror(code))
    except MemoryError:
        raise
    except Exception:
        return OSError(code, os.strerror(code))


def _fixed_text_rebuild(exc: BaseException) -> BaseException | None:
    """`exc`'s own type around `MEMORY_TEXT`, or None when the constructor refuses it or the
    result no longer reads as a memory failure."""
    try:
        rebuilt = type(exc)(MEMORY_TEXT)
    except MemoryError:
        raise
    except Exception:
        return None
    return rebuilt if is_memory_failure(rebuilt) else None


FailureKind = Literal["typed_memory", "resource", "text_memory"]


@dataclass(frozen=True, slots=True)
class ClassifiedFailure:
    """A recognised memory or resource failure. `fresh` is the value-free replacement (no chain,
    no filename, fixed text), or None when the type cannot be rebuilt. Raise it after the
    `except` block closes, `from None`, as `deny` advises: raising inside the block sets
    `__context__` to the original error."""

    kind: FailureKind
    fresh: BaseException | None


def classified_failure(
    exc: BaseException, *, inherited_id: int | None = None
) -> ClassifiedFailure | None:
    """Classify `exc` for a boundary that must not forward its text, or None when it is none of
    these. A typed memory error anywhere in the chain wins; then a direct disk or quota
    `OSError`; then a direct failure the worker recognises by wording. Build the result in the
    handler and raise `fresh` outside it (see `ClassifiedFailure`). Rebuilding `fresh` can raise
    `MemoryError`, which is not swallowed. `inherited_id` is read as in `typed_memory_member`."""
    member = typed_memory_member(exc, inherited_id=inherited_id)
    if member is not None:
        if isinstance(member, OSError):
            return ClassifiedFailure("typed_memory", _errno_rebuild(member))
        return ClassifiedFailure("typed_memory", _fixed_text_rebuild(member))
    if isinstance(exc, OSError) and exc.errno in _RESOURCE_ERRNOS:
        return ClassifiedFailure("resource", _errno_rebuild(exc))
    if isinstance(exc, Exception) and is_memory_failure(exc, inherited_id=inherited_id):
        return ClassifiedFailure("text_memory", _fixed_text_rebuild(exc))
    return None


def fresh_resource_failure(
    exc: BaseException, *, inherited_id: int | None = None
) -> BaseException | None:
    """A fresh, value-free copy of a memory or storage failure, else None. The one rule every
    `reasons.refusal_boundary` applies before its domain fallback."""
    found = classified_failure(exc, inherited_id=inherited_id)
    if found is None:
        return None
    return found.fresh if found.fresh is not None else MemoryError()
