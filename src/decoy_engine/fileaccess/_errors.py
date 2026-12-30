"""Denial hygiene: field-key encoding and boundary scrubbing.

A denial names only a config position, its names passed through the name policy and bounded so a table or column name
carrying control characters cannot forge a log line (CWE-117) and no locator, path,
basename or third-party error text rides with it (CWE-209).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from typing import Any, NewType, TypeVar

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError, name_text
from decoy_engine._safe_text import passes_by_type, resource_oserror_copy, resurface_scrubbed
from decoy_engine._safe_text._name import approve_name
from decoy_engine.errors import ConnectorError
from decoy_engine.fileaccess._types import (
    DenialKind,
    FileAccessDenied,
    FileAccessReadError,
    FileAccessUnavailable,
)

EncodedKey = NewType("EncodedKey", str)

_MAX_KEY = 256
# The config positions that hold names. A match alternates engine text (even groups) and a name
# (odd groups); everything outside these shapes is judged as one name.
_PLACES = (
    re.compile(r"(targets\.)(.*)(\.layout\.columns\.)(.*)", re.DOTALL),
    re.compile(
        r"((?:subset\.)?sources\.|targets\.)(.*)(\.(?:path|column_names_file|layout))", re.DOTALL
    ),
    re.compile(r"(discovery\.tables\.)(.*)", re.DOTALL),
    re.compile(
        r"(tables\.)(.*?)(\.(?:columns|generate_columns)\.)(.*?)"
        r"((?:\.(?:file|snapshot_file|codeset|code_set\.corpus_source|joint_mask\.reference))?)",
        re.DOTALL,
    ),
)
_ROOTS = frozenset({"sources", "targets", "tables", "subset", "discovery"})
_TRUNCATED = "...[truncated]"
T = TypeVar("T")

# A descriptor path (`/proc/self/fd/<n>`, `/dev/fd/<n>`) is the locator a strict policy hands a
# library. The specific one is redacted by pair, but a third-party message may name a different
# fd number than the handle we recorded; any descriptor path is a locator, so collapse the whole
# form (CWE-209). No field position is known for an unrecognized fd, so it goes to a fixed marker.
_FD_PATH_RE = re.compile(r"/proc/self/fd/\d+|/dev/fd/\d+")
_FD_REDACTED = "<redacted>"


def safe_place(key: str) -> str:
    """`key` with each name in it as the name policy shows it (`name_text`). Errors and strict
    handles show this; a grant is matched on the request's exact key."""
    for place in _PLACES:
        found = place.fullmatch(key)
        if found:
            parts = enumerate(found.groups())
            return "".join(name_text(part) if at % 2 else part for at, part in parts)
    if approve_name(key) is not None:
        return key
    root = key.partition(".")[0]
    return f"{root}.<name>" if root in _ROOTS else "<name>"


def encode_field_key(key: str) -> EncodedKey:
    """The key as a message shows it: `safe_place`, bounded to 256 characters with a marker. No
    name that is not printable passes the policy, so nothing is left to escape."""
    shown = safe_place(str(key))
    if len(shown) > _MAX_KEY:
        shown = shown[: _MAX_KEY - len(_TRUNCATED)] + _TRUNCATED
    return EncodedKey(shown)


def deny(field_key: str, *, kind: DenialKind | None = None) -> FileAccessDenied:
    """A fresh denial with nothing chained. Build it outside any `except` that holds a
    library error, and raise it `from None`. `kind` is the optional closed no-follow reason."""
    exc = FileAccessDenied(field_key, kind=kind)
    exc.__suppress_context__ = True
    return exc


def has_denial(exc: BaseException | None) -> bool:
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, FileAccessDenied):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


def scrub(exc: BaseException) -> BaseException:
    """The exception that may cross a process, API or log boundary.

    A chain that holds a denial becomes one fresh denial with no cause, context or
    traceback (so no frame locals are reachable); anything else is returned as it is."""
    inner: BaseException | None = exc
    seen: set[int] = set()
    while inner is not None and id(inner) not in seen:
        if isinstance(inner, FileAccessDenied):
            fresh = FileAccessDenied(inner.field_key, encoded=True, kind=inner.kind)
            fresh.__cause__ = None
            fresh.__context__ = None
            fresh.__suppress_context__ = True
            return fresh.with_traceback(None)
        seen.add(id(inner))
        inner = inner.__cause__ or inner.__context__
    return exc


def redact_locators(text: str, pairs: Iterable[tuple[str, str]]) -> str:
    """`text` with each locator replaced by the display name given for it.

    For third-party text that names the file it was handed: under a strict policy that is the
    descriptor path (`/proc/self/fd/<n>`) as well as the original locator. Longest first, so a
    locator that contains another is replaced whole. Where locator and display are equal (the
    ambient policy) nothing changes."""
    out = text
    for locator, display in sorted(pairs, key=lambda p: len(p[0]), reverse=True):
        if locator and locator != display:
            out = out.replace(locator, display)
    return _FD_PATH_RE.sub(_FD_REDACTED, out)


def _resurface(exc: Exception) -> Exception | None:
    """The exception to raise for a failure the caller must still classify, or None when it
    is an ordinary library failure (a read error).

    By-type failures keep their object, except a resource `OSError`, rebuilt without the
    filename the library puts there. Text-recognised failures go through `resurface_scrubbed`
    because that text can carry a cell value."""
    rebuilt = resource_oserror_copy(exc)
    if rebuilt is not None:
        return rebuilt
    if passes_by_type(exc):
        return exc
    return resurface_scrubbed(exc)


def is_source_read_refusal(exc: BaseException) -> bool:
    """The coded refusal of the source-read conversion (`arrow_to_frame`'s callback): it names
    the column, never a value, and is raised with no cause or context, so a guard passes it
    unchanged. Any other error from that conversion is scrubbed like a library failure."""
    return (
        isinstance(exc, ExecutionError)
        and exc.code == reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE
        and exc.__cause__ is None
        and exc.__suppress_context__
    )


def guarded(display: str, strict: bool, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run a library call. Under a strict policy a library failure becomes the typed
    `FileAccessReadError` naming only `display`; memory and disk-resource failures keep
    their class; a denial or a connector error from inside passes unchanged. Under the local
    policy the call is made as it is, so CLI text is unchanged. The new error is raised after
    the `except` block closes so no library error is left as its `__context__`."""
    return guarded_with_parser_errors(display, strict, (), fn, *args, **kwargs)


def guarded_with_parser_errors(
    display: str,
    strict: bool,
    parser_errors: tuple[type[Exception], ...],
    fn: Callable[..., T],
    *args: Any,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
    **kwargs: Any,
) -> T:
    """`guarded`, except the named parser error types also pass through unchanged.

    For a caller that classifies a parse failure itself and raises its own value-free coded
    refusal (the library text can carry a cell value, so the caller must never forward it).
    Every other library failure maps exactly as in `guarded`. The one place a library error
    type is allowed past a strict policy; adapters name the types, never a caller.

    `decoder_passthrough` is the same door for failures a type cannot name (a decoder `OSError` with no
    errno, an optional backend's error): it is asked while the library's own exception is still
    in hand, and a True answer re-raises it for a caller that replaces it with a coded refusal."""
    if not strict:
        return fn(*args, **kwargs)
    caught: Exception
    try:
        return fn(*args, **kwargs)
    except (FileAccessDenied, FileAccessReadError, FileAccessUnavailable, StopIteration):
        # FileAccessUnavailable is only raised at the policy/open and txn layers today, never by a
        # library read/write of an open handle; passing it through is defensive, not load-bearing.
        raise
    except ConnectorError:
        # Raised by the engine's own stream under the library (a cloud range read), with fixed
        # text and a kind the caller branches on; a read error would lose both.
        raise
    except parser_errors:
        raise
    except MemoryError:
        raise
    except Exception as exc:
        if is_source_read_refusal(exc) or (
            decoder_passthrough is not None and decoder_passthrough(exc)
        ):
            raise
        caught = exc
    # Rebuilt outside the handler: a rebuild fault then carries no library error as its context.
    # `caught` is deleted on every exit, so no frame of the error raised here keeps the library
    # error, which can carry a cell value.
    try:
        resurfaced = _resurface(caught)
        if resurfaced is caught:
            raise caught
        if resurfaced is not None:
            raise resurfaced from None
        raise read_error(display) from None
    finally:
        del caught


def read_error(field_key: str) -> FileAccessReadError:
    exc = FileAccessReadError(field_key)
    exc.__suppress_context__ = True
    return exc


def guarded_iter(
    display: str,
    strict: bool,
    it: Iterable[T],
    parser_errors: tuple[type[Exception], ...] = (),
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
) -> Iterator[T]:
    """Step an iterator under `guarded` semantics (`guarded_with_parser_errors` when
    `parser_errors` is given). Under the local policy it is a plain `yield from`, so CLI text
    is unchanged."""
    if not strict:
        yield from it
        return
    iterator = iter(it)
    while True:
        try:
            item = guarded_with_parser_errors(
                display,
                True,
                parser_errors,
                next,
                iterator,
                decoder_passthrough=decoder_passthrough,
            )
        except StopIteration:
            return
        yield item
