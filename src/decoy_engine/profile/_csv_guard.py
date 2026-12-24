"""The byte guard of the CSV reader: one stream that refuses a NUL byte and a lone CR.

Pandas and the stdlib `csv` parser disagree about both bytes, so neither is admitted. Only LF
and CRLF endings are reconcilable. The guard sits between the decompressed file and the parser
and checks every byte the parser pulls, so there is no separate pass that could disagree with
what the parser consumes.

Rule: the guard sees exactly the bytes the parser reads from it, read-ahead included. A
prohibited byte in any of them refuses the read. A bounded read (`nrows`) therefore refuses a
NUL that sits inside the parser's read-ahead window after the last row it returns, and does not
refuse one far beyond that window. This is fail-closed and deterministic for a given parser.

A CR is released to the parser only together with the LF that follows it. A CR at the end of a
read is held back until the next read shows the next byte, and a CR at end of file is refused.
The checks use C-speed `in`, `find` and `count`, with no per-record Python work.

Both refusals are built by the caller and raised directly, so nothing is chained.
"""

from __future__ import annotations

import contextlib
import io
import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, BinaryIO, TextIO

from decoy_engine.fileaccess import FileHandle
from decoy_engine.profile._csv_decode import csv_compression, decompressed

if TYPE_CHECKING:
    from decoy_engine.errors import PipelineValidationError

Refusal = Callable[[], "PipelineValidationError"]

_PIECE = 1 << 16


class GuardedBytes(io.BufferedIOBase):
    """A readable byte stream over `open_source()` that refuses a NUL and a lone CR.

    The source is opened on the first read, so an open failure surfaces inside the parser
    call, where the file-access policy translates it as it does for any read.
    """

    def __init__(
        self, open_source: Callable[[], BinaryIO], on_nul: Refusal, on_lone_cr: Refusal
    ) -> None:
        super().__init__()
        self._open_source = open_source
        self._on_nul = on_nul
        self._on_lone_cr = on_lone_cr
        self._source: BinaryIO | None = None
        self._ready = b""
        self._held_cr = False

    def readable(self) -> bool:
        return True

    def _vet(self, data: bytes) -> bytes:
        """`data`, vetted. A trailing CR is held back for the next read."""
        if b"\x00" in data:
            raise self._on_nul()
        if b"\r" not in data:
            return data
        if data.endswith(b"\r"):
            self._held_cr = True
            data = data[:-1]
        if data.count(b"\r") != data.count(b"\r\n"):
            raise self._on_lone_cr()
        return data

    def _refill(self, size: int) -> bytes:
        if self._source is None:
            self._source = self._open_source()
        while True:
            chunk = self._source.read(size)
            held, self._held_cr = self._held_cr, False
            if not chunk:
                if held:
                    raise self._on_lone_cr()
                return b""
            data = self._vet(b"\r" + chunk if held else chunk)
            if data:
                return data

    def read(self, size: int | None = -1) -> bytes:
        if size is None or size < 0:
            parts: list[bytes] = [self._ready]
            self._ready = b""
            while piece := self._refill(_PIECE):
                parts.append(piece)
            return b"".join(parts)
        if size == 0:
            return b""
        if not self._ready:
            self._ready = self._refill(size)
        if len(self._ready) <= size:
            out, self._ready = self._ready, b""
            return out
        out, self._ready = self._ready[:size], self._ready[size:]
        return out

    def read1(self, size: int = -1) -> bytes:
        return self.read(size if size > 0 else _PIECE)

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def readinto1(self, buffer: Any) -> int:
        return self.readinto(buffer)


class GuardedHandle:
    """A `FileHandle` view whose library stream is the guarded, decompressed file.

    Everything but the stream is the wrapped handle's: its display name, strictness and `stat`.
    The wrapped handle is opened by the file-access policy on `__enter__`, so a denied path
    fails there as it does for any read.
    """

    def __init__(
        self,
        open_handle: Callable[[], FileHandle],
        compression: str | None,
        on_nul: Refusal,
        on_lone_cr: Refusal,
    ) -> None:
        self._open_handle = open_handle
        self._compression = compression
        self._on_nul = on_nul
        self._on_lone_cr = on_lone_cr
        self._stack = contextlib.ExitStack()
        self._inner: FileHandle | None = None

    @property
    def _handle(self) -> FileHandle:
        assert self._inner is not None  # noqa: S101 - used only inside the `with`
        return self._inner

    @property
    def display(self) -> str:
        return self._handle.display

    @property
    def strict(self) -> bool:
        return bool(getattr(self._handle, "strict", True))

    def __enter__(self) -> GuardedHandle:
        self._inner = self._stack.enter_context(self._open_handle())
        return self

    def __exit__(self, *exc: object) -> None:
        self._stack.close()

    def _plain(self) -> BinaryIO:
        handle = self._handle
        raw = self._stack.enter_context(handle.open_binary())
        codec = (
            csv_compression(handle.display) if self._compression == "infer" else self._compression
        )
        plain: BinaryIO = self._stack.enter_context(decompressed(raw, codec))
        return plain

    def library_path(self) -> Any:
        """The guarded stream: the parser reads this instead of the file."""
        return GuardedBytes(self._plain, self._on_nul, self._on_lone_cr)

    def text(self, encoding: str) -> TextIO:
        """The guarded stream as text with newlines untranslated, for a record scan."""
        return io.TextIOWrapper(self.library_path(), encoding=encoding, newline="")

    def stat(self) -> os.stat_result:
        return self._handle.stat()


__all__ = ["GuardedBytes", "GuardedHandle", "Refusal"]
