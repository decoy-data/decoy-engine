"""Read a whole file through the installed policy: the one helper small readers share."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable

from decoy_engine._safe_text import passes_by_type, resurface_scrubbed
from decoy_engine._safe_text._locator import scan_locator
from decoy_engine.fileaccess._entry import current, is_ambient
from decoy_engine.fileaccess._errors import encode_field_key
from decoy_engine.fileaccess._types import FileRequest, FileRole


def read_all(role: FileRole, locator: str, field_key: str, limit: int | None = None) -> bytes:
    """The bytes of one file the installed policy authorizes for `role`.

    Errors from a local read are the plain `OSError` the caller always saw, so CLI text is
    unchanged; a strict policy raises the one denial instead."""
    handle = current().open_read(FileRequest(role, "read", locator, field_key))
    try:
        return handle.read_all(limit)
    finally:
        handle.close()


def read_text(role: FileRole, locator: str, field_key: str, encoding: str = "utf-8") -> str:
    """Like `read_all`, decoded in text mode so newline translation matches `open(..., "r")`."""
    handle = current().open_read(FileRequest(role, "read", locator, field_key))
    try:
        with handle.open_text(encoding) as stream:
            return stream.read()
    finally:
        handle.close()


def read_checked(
    role: FileRole, locator: str, field_key: str, check: Callable[[os.stat_result], None]
) -> bytes:
    """The bytes of one authorized file, with `check` run first on `fstat` of the descriptor the
    bytes are then read from. Nothing re-resolves the locator after the check (a path `stat`
    followed by a second open is the check-then-use race). A regular file is read with `pread`
    from offset 0 so a shared descriptor's offset is untouched (without `pread`, after a seek to
    0); anything else is read in order.
    The descriptor is closed on every exit."""
    handle = current().open_read(FileRequest(role, "read", locator, field_key))
    try:
        fd = handle.fileno()
        info = os.fstat(fd)
        check(info)
        chunks: list[bytes] = []
        regular = stat.S_ISREG(info.st_mode)
        offset = 0
        positional = regular and hasattr(os, "pread")
        if regular and not positional:  # Windows: same descriptor, read from its start
            os.lseek(fd, 0, os.SEEK_SET)
        while True:
            data = os.pread(fd, 1 << 16, offset) if positional else os.read(fd, 1 << 16)
            if not data:
                return b"".join(chunks)
            chunks.append(data)
            offset += len(data)
    except BaseException:
        # A read that fails part way, or a failing close, must not leave the bytes already read
        # in this frame: the role is SECRET for the mask secret (`_opaque`).
        chunks = data = None  # type: ignore[assignment]
        raise
    finally:
        try:
            handle.close()
        except BaseException:
            chunks = data = None  # type: ignore[assignment]
            raise


def shown(locator: str, field_key: str) -> str:
    """What an engine message may call a file: the locator under the ambient CLI policy with
    any credentials replaced (`scan_locator`, the one decision), the encoded config position
    under any other."""
    return scan_locator(locator).shown if is_ambient() else encode_field_key(field_key)


def keeps_class(exc: BaseException) -> bool:
    """True when a handler that translates, stores or swallows an exception raised from a file
    call must re-raise it unchanged under a strict policy: a policy decision, a typed read
    error, and the failures callers classify by type or by the memory predicate (memory, a
    full disk or quota). Always False under the ambient policy, whose handlers keep today's
    behavior. Under a strict policy a text rebuild that runs out of memory raises `MemoryError`."""
    if is_ambient():
        return False
    if isinstance(exc, Exception) and passes_by_type(exc):
        return True
    from decoy_engine.fileaccess._types import (
        FileAccessDenied,
        FileAccessReadError,
        FileAccessUnavailable,
    )

    if isinstance(exc, (FileAccessDenied, FileAccessReadError, FileAccessUnavailable)):
        return True
    return isinstance(exc, Exception) and resurface_scrubbed(exc) is not None
