"""The one pinned, bounded SFTP read and the one SFTP failure classifier.

`iter_sftp_file` is the only place the engine reads a remote file over SFTP. It asks for at most
1 MiB per request and never past the size seen at open, and it pins the file to the open handle:
size, mtime and file type come once from `fstat` on that handle, and a new `fstat` must match them
before each piece is yielded. SFTP v3 has no inode, change time, version id or content hash, so a
same-size rewrite inside one second, or an mtime set back, is not detected (accidental changes
only, the V1 threat model).

`sftp_error` is the one exception-to-kind table. Every failure leaves with fixed text chosen by
kind, never SDK or server text, and nothing chained. Callers raise its result after their
`except` block closes (the `_clients._call` rule).

paramiko is read from `sys.modules` and never imported here: when it was never imported, no
paramiko exception can exist. A class a stub or an older paramiko lacks is skipped.
"""

from __future__ import annotations

import stat as stat_lib
import sys
from collections.abc import Iterator
from typing import Any

from decoy_engine.connectors._clients import _call, _classified, refreshed_error, source_changed
from decoy_engine.errors import ConnectorErrorKind
from decoy_engine.sdk import ConnectorError, PermanentError, TransientError

__all__ = ["SFTP_REQUEST_TIMEOUT_S", "iter_sftp_file", "sftp_error"]

_PROVIDER = "SFTP"

# One piece per read. Matches the S3 connector. paramiko splits it into 32 KiB requests.
_CHUNK_BYTES = 1 * 1024 * 1024

# Seconds a blocking channel I/O wait may take with no progress. Read at call time (the
# connect reads it from this module), so tests can shorten it.
SFTP_REQUEST_TIMEOUT_S: float = 60.0

# Exception classes by paramiko name, most specific first. Each row is one kind.
_PARAMIKO_ROWS: tuple[tuple[tuple[str, ...], ConnectorErrorKind], ...] = (
    (("BadHostKeyException",), "host_key_rejected"),
    (
        ("BadAuthenticationType", "AuthenticationException", "PasswordRequiredException"),
        "credentials",
    ),
    (("SSHException",), "transient"),
)


def _paramiko_classes(names: tuple[str, ...]) -> tuple[type, ...]:
    module = sys.modules.get("paramiko")
    if module is None:
        return ()
    found = (getattr(module, name, None) for name in names)
    return tuple(c for c in found if isinstance(c, type))


def _close_errors() -> tuple[type[BaseException], ...]:
    """What a failed `close` of a handle can raise: an OS or protocol error, not a bug. It is
    swallowed whether or not an error is already in flight, so a close failure never replaces the
    typed error of a failed read."""
    return (OSError, EOFError, *_paramiko_classes(("SSHException", "SFTPError")))


def _kind(exc: BaseException) -> ConnectorErrorKind:
    for names, kind in _PARAMIKO_ROWS:
        classes = _paramiko_classes(names)
        if classes and isinstance(exc, classes):
            return kind
    if isinstance(exc, FileNotFoundError):
        return "not_found"
    if isinstance(exc, PermissionError):
        return "access_denied"
    if isinstance(exc, OSError | EOFError):  # socket.timeout and ConnectionResetError are OSError
        return "transient"
    return "unexpected"  # paramiko.SFTPError (protocol errors) and anything else


def sftp_error(exc: BaseException) -> ConnectorError:
    """Classify an SFTP failure into a typed SDK error with fixed, value-free text.

    A typed engine error keeps its class and kind. The original is never kept, so neither
    `__cause__` nor `__context__` can carry SDK text."""
    if isinstance(exc, TransientError | PermanentError):
        return refreshed_error(exc, _PROVIDER)
    return _classified(_PROVIDER, _kind(exc))


def _try(call: Any, *args: Any) -> Any:
    return _call(sftp_error, call, *args)


def _pin(attrs: Any) -> tuple[Any, Any, Any]:
    """(size, mtime, type bits) from one set of attributes; a missing size or mtime is a change."""
    size = getattr(attrs, "st_size", None)
    mtime = getattr(attrs, "st_mtime", None)
    if size is None or mtime is None:
        raise source_changed(_PROVIDER)
    return size, mtime, getattr(attrs, "st_mode", None)


def _require_regular(mode: int | None) -> None:
    if mode is not None and not stat_lib.S_ISREG(mode):
        raise _classified(_PROVIDER, "unexpected")


def iter_sftp_file(sftp: Any, path: str) -> Iterator[bytes]:
    """The bytes of one remote regular file in pieces of at most 1 MiB, pinned to the file at open.

    Step 0 refuses a FIFO, device or directory before the open (OpenSSH opens without
    O_NONBLOCK, so a FIFO open would block the server). The handle is closed on every exit."""
    _require_regular(getattr(_try(sftp.stat, path), "st_mode", None))
    fp = _try(sftp.file, path, "rb")
    try:
        pin = _pin(_try(fp.stat))
        _require_regular(pin[2])
        left = pin[0]
        while left > 0:
            ask = min(_CHUNK_BYTES, left)
            piece = _try(fp.read, ask)
            if len(piece) != ask:
                raise source_changed(_PROVIDER)  # truncated, or a server that sent too much
            if _pin(_try(fp.stat)) != pin:
                raise source_changed(_PROVIDER)
            left -= ask
            yield piece
    finally:
        try:
            fp.close()
        except _close_errors():
            pass  # the bytes were already checked
