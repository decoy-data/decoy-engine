"""The byte guard of every CSV read: refuse a NUL byte and a lone CR.

Pandas, the stdlib `csv` parser and Arrow disagree about both bytes, so no reader admits them.
Only LF and CRLF endings are reconcilable. This module is the one decision: `ByteVet` is the
rule over a sequence of byte pieces and `GuardedBytes` puts it between a stream and a parser.
The local and cloud readers (`profile/_csv_reader.py` owns their refusal text) and the Arrow
chunk reader (`bounded_reader.py`) all use it. The caller supplies the two refusals, so this
module holds no error text.

Rule: the guard sees exactly the bytes the parser reads from it, read-ahead included. A
prohibited byte in any of them refuses the read. A bounded read (`nrows`) therefore refuses a
NUL that sits inside the parser's read-ahead window after the last row it returns, and does not
refuse one far beyond that window. This is fail-closed and deterministic for a given parser.

A CR is released to the parser only together with the LF that follows it. A CR at the end of a
piece is held back until the next piece shows the next byte, and a CR at the end of the data
is refused. The checks use C-speed `in`, `find` and `count`, with no per-record Python work.

Both refusals are built by the caller's builders and raised directly, so nothing is chained.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any, BinaryIO, Protocol

Refusal = Callable[[], Exception]
Watch = Callable[[bytes], bool]

_PIECE = 1 << 16


class PieceCheck(Protocol):
    """A further check of the vetted bytes. It returns the bytes for the parser, which can be fewer
    or later, and raises its own refusal before the parser gets what is wrong."""

    def feed(self, piece: bytes) -> bytes: ...

    def end(self) -> bytes: ...


class ByteVet:
    """The rule over a sequence of pieces. `feed` returns the piece vetted, `end` closes it.

    A trailing CR is held back and prepended to the next piece. `end` refuses a held CR.
    """

    def __init__(self, on_nul: Refusal, on_lone_cr: Refusal) -> None:
        self._on_nul = on_nul
        self._on_lone_cr = on_lone_cr
        self._held_cr = False

    def feed(self, piece: bytes) -> bytes:
        held, self._held_cr = self._held_cr, False
        data = b"\r" + piece if held else piece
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

    def end(self) -> None:
        if self._held_cr:
            raise self._on_lone_cr()


class GuardedBytes(io.BufferedIOBase):
    """A readable byte stream over `open_source()` that refuses a NUL and a lone CR.

    The source is opened on the first read, so an open failure surfaces inside the parser
    call, where the file-access policy translates it as it does for any read.
    """

    def __init__(
        self,
        open_source: Callable[[], BinaryIO],
        on_nul: Refusal,
        on_lone_cr: Refusal,
        watch: Watch | None = None,
        check: PieceCheck | None = None,
    ) -> None:
        super().__init__()
        self._open_source = open_source
        self._vet = ByteVet(on_nul, on_lone_cr)
        # Sees each vetted piece before the parser does; True ends the stream before that piece.
        self._watch = watch
        self._check = check
        self._source: BinaryIO | None = None
        self._ready = io.BytesIO()  # a piece can be longer than what is asked for: a long line
        self._ended = False

    @property
    def check(self) -> PieceCheck | None:
        return self._check

    def readable(self) -> bool:
        return True

    def _refill(self, size: int) -> bytes:
        if self._source is None:
            self._source = self._open_source()
        while not self._ended:
            chunk = self._source.read(size)
            if chunk:
                data = self._vet.feed(chunk)
                if self._check is not None:
                    data = self._check.feed(data)
            else:
                self._ended = True
                self._vet.end()
                data = b"" if self._check is None else self._check.end()
            if data:
                return b"" if self._watch is not None and self._watch(data) else data
        return b""

    def read(self, size: int | None = -1) -> bytes:
        if size is None or size < 0:
            parts = [self._ready.read()]
            while piece := self._refill(_PIECE):
                parts.append(piece)
            return b"".join(parts)
        if size == 0:
            return b""
        if out := self._ready.read(size):
            return out
        self._ready = io.BytesIO(self._refill(size))
        return self._ready.read(size)

    def read1(self, size: int = -1) -> bytes:
        return self.read(_PIECE if size < 0 else size)

    def close(self) -> None:
        if not self.closed and self._source is not None:
            self._source.close()
        super().close()

    def readinto(self, buffer: Any) -> int:
        data = self.read(len(buffer))
        buffer[: len(data)] = data
        return len(data)

    def readinto1(self, buffer: Any) -> int:
        return self.readinto(buffer)


__all__ = ["ByteVet", "GuardedBytes", "PieceCheck", "Refusal", "Watch"]
