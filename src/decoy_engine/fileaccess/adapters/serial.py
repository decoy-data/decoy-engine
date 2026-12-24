"""Serialization adapter: JSON, YAML, text and bytes over policy capabilities."""

from __future__ import annotations

import bz2
import errno
import gzip
import json
import lzma
import os
import tarfile
import zipfile
from collections.abc import Callable
from typing import Any, BinaryIO

import pyarrow as pa
import yaml

from decoy_engine.fileaccess._errors import guarded, guarded_with_parser_errors
from decoy_engine.fileaccess._types import FileHandle, StageDir


def _strict(handle: FileHandle) -> bool:
    return bool(getattr(handle, "strict", True))


def read_all(handle: FileHandle, limit: int | None = None) -> bytes:
    return guarded(handle.display, _strict(handle), handle.read_all, limit)


def read_text(handle: FileHandle, encoding: str = "utf-8") -> str:
    return guarded(handle.display, _strict(handle), read_all(handle).decode, encoding)


def json_load(handle: FileHandle) -> Any:
    return guarded(handle.display, _strict(handle), json.loads, read_all(handle))


def yaml_safe_load(handle: FileHandle) -> Any:
    """Parse YAML from an open text handle. Under the ambient policy a YAML error names the file
    as it always did; under a strict policy `guarded` replaces it with a locator-free
    `FileAccessReadError`."""
    with handle.open_text() as fh:
        return guarded(handle.display, _strict(handle), yaml.safe_load, fh)


def write_text(txn: StageDir, component: str, text: str, encoding: str = "utf-8") -> None:
    """Write `text` as a new file of the stage."""
    with os.fdopen(txn.create_file(component), "wb") as fh:
        fh.write(text.encode(encoding))


def write_bytes(txn: StageDir, component: str, data: bytes) -> None:
    with os.fdopen(txn.create_file(component), "wb") as fh:
        fh.write(data)


def write_durable(fd: int, data: bytes) -> None:
    """Write every byte to a stage descriptor, fsync it, close it; any failure is raised.

    The raw descriptor (not a buffered handle) so a short write is retried and a write, fsync
    or close error reaches the caller instead of being lost in a buffer flush (POSIX; the
    durable-rename sequence of SQLite and PostgreSQL)."""
    failed = True
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            if written <= 0:
                raise OSError(errno.EIO, os.strerror(errno.EIO))
            view = view[written:]
        os.fsync(fd)
        failed = False
    finally:
        if failed:
            try:
                os.close(fd)
            except OSError:
                pass
    os.close(fd)


class _Decoded:
    """A decoding stream and what lies under it: closing it closes them all."""

    def __init__(self, stream: Any, *owners: Any) -> None:
        self._stream = stream
        self._owners = owners

    def read(self, size: int) -> bytes:
        return self._stream.read(size)

    def close(self) -> None:
        for part in (self._stream, *self._owners):
            part.close()


def _open_decoded(handle: FileHandle, codec: str | None) -> _Decoded | None:
    raw = handle.open_binary()
    opened = False
    try:
        if codec == "zip":
            archive = zipfile.ZipFile(raw)
            names = archive.namelist()
            if len(names) != 1:
                return None
            stream = _Decoded(archive.open(names[0]), archive, raw)
        elif codec == "tar":
            tar = tarfile.open(fileobj=raw, mode="r:*")  # noqa: SIM115 -- closed by _Decoded
            members = tar.getmembers()
            if len(members) != 1 or not members[0].isfile():
                return None
            stream = _Decoded(tar.extractfile(members[0]), tar, raw)
        elif codec == "gzip":
            stream = _Decoded(gzip.GzipFile(fileobj=raw), raw)
        elif codec == "bz2":
            stream = _Decoded(bz2.BZ2File(raw), raw)
        elif codec == "xz":
            stream = _Decoded(lzma.LZMAFile(raw), raw)  # noqa: SIM115 -- closed by _Decoded
        elif codec == "zstd":
            stream = _Decoded(pa.CompressedInputStream(raw, "zstd"), raw)
        else:
            stream = _Decoded(raw)
        opened = True
        return stream
    finally:
        if not opened:
            raw.close()


def decoded_stream(
    handle: FileHandle,
    codec: str | None,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
) -> BinaryIO | None:
    """The decoded bytes of `handle` as a stream, read in sized reads only; None when a zip or
    tar does not hold exactly one member. A zip or tar is opened here and can fail here."""
    return guarded_with_parser_errors(  # type: ignore[return-value]
        handle.display,
        _strict(handle),
        (),
        _open_decoded,
        handle,
        codec,
        decoder_passthrough=decoder_passthrough,
    )


def read_piece(
    handle: FileHandle,
    stream: BinaryIO,
    size: int,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
) -> bytes:
    """One `stream.read(size)` of a stream opened from `handle`."""
    return guarded_with_parser_errors(
        handle.display,
        _strict(handle),
        (),
        stream.read,
        size,
        decoder_passthrough=decoder_passthrough,
    )
