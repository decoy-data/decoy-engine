"""Ranged reads over a cloud object: one fetch checked for a short read, a span in pieces, and
a seekable file that serves pyarrow's footer and column-chunk reads from byte ranges."""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from decoy_engine.connectors import _clients
from decoy_engine.profile._csv_reader import resolve_csv_dialect

# The largest single ranged response; a Parquet column chunk over this is read in pieces.
_RANGE_PIECE_BYTES = 8 << 20

Fetch = Callable[[int, int], bytes]


def _exact(fetch: Fetch, start: int, end_inclusive: int, provider: str) -> bytes:
    """One ranged fetch; fewer bytes than asked means the object changed under the read."""
    data = fetch(start, end_inclusive)
    if len(data) != end_inclusive - start + 1:
        raise _clients.source_changed(provider)
    return data


def _fetch_span(fetch: Fetch, start: int, end_inclusive: int, provider: str) -> bytes:
    """`start..end_inclusive` as requests of at most `_RANGE_PIECE_BYTES` each."""
    out = bytearray()
    for lo in range(start, end_inclusive + 1, _RANGE_PIECE_BYTES):
        out += _exact(fetch, lo, min(lo + _RANGE_PIECE_BYTES, end_inclusive + 1) - 1, provider)
    return bytes(out)


# ---------------------------------------------------------------------
# Seekable ranged file: lets pyarrow read a Parquet footer + batches from a
# remote object via byte-range fetches instead of a whole-object download.
# ---------------------------------------------------------------------


class _RangeFileReader(io.RawIOBase):
    """A read-only seekable file backed by a `fetch(start, end_inclusive)`.

    pyarrow needs random access to read a Parquet footer (stored at the end of
    the file) and then decode selected row groups; this adapter serves those
    reads from byte-range requests so only the bytes pyarrow asks for cross the
    wire. `fetch` returns the inclusive `[start, end]` byte range; one buffer is
    filled with requests of at most `piece` bytes, each checked for a short read.
    """

    def __init__(
        self, size: int, fetch: Fetch, provider: str, piece: int = _RANGE_PIECE_BYTES
    ) -> None:
        super().__init__()
        self._size = size
        self._fetch = fetch
        self._provider = provider
        self._piece = piece
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self._pos = offset
        elif whence == io.SEEK_CUR:
            self._pos += offset
        elif whence == io.SEEK_END:
            self._pos = self._size + offset
        else:  # pragma: no cover -- io module only defines the three above
            raise ValueError(f"invalid whence {whence!r}")
        return self._pos

    def readinto(self, buffer: Any) -> int:
        want = len(buffer)
        if want == 0 or self._pos >= self._size:
            return 0
        view = memoryview(buffer).cast("B")
        stop = min(self._pos + want, self._size)
        done = 0
        while self._pos < stop:
            end = min(self._pos + self._piece, stop)
            data = _exact(self._fetch, self._pos, end - 1, self._provider)
            view[done : done + len(data)] = data
            done += len(data)
            self._pos = end
        return done


def _line_ends(data: bytes) -> int:
    """How many lines `data` ends: a bound on the rows in it. The bytes are vetted, so a line
    ends at an LF (alone or after a CR); a trailing CR is undecided and ends nothing yet."""
    return data.count(b"\n")


def declared_of(descriptor: Mapping[str, Any]) -> Sequence[str]:
    """The columns with a declared type of a CSV object, from the one dialect such an object has: a
    header and commas."""
    return resolve_csv_dialect({**descriptor, "has_header": True}).lexeme_columns
