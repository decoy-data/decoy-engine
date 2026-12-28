"""Number text that pandas 2 cannot read: an exponent of ten or more digits.

`precise_xstrtod`, the number parser behind `pandas.read_csv` and `pandas.to_numeric`, adds up the
exponent in a 32-bit integer. Ten significant digits can overflow it. The Linux builds then read
outside a table and the process dies (`1e2147483648`); every build can return a wrong number
(`1e4294967298` gives 100). The text after the exponent does not matter, so an id such as
`8849e16348876223060ed1` is affected too. pandas 3.0 fixed it; the 2.3 line did not.

This module is the one rule for such text. It needs no pandas.
"""

from __future__ import annotations

import re

_SAFE_EXPONENT = "9" * 9  # as far out of range as the real one, and it fits 32 bits
_SHORTEST = len("1e1234567890")
LONG_EXPONENT = re.compile(
    r"(\s*[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)[eE][+-]?)0*[1-9][0-9]{9,}",
)


def shorten_exponent(cell: object) -> str | bytes | None:
    """`cell` with its exponent cut to nine digits, or None when `cell` is safe as it is.

    The number stays out of the float range on the same side, so a parser gives what it gives for
    `1e400` or `1e-400`. Bytes count: `to_numeric` reads them as text."""
    if not isinstance(cell, (str, bytes)) or len(cell) < _SHORTEST:
        return None
    text = cell.decode("latin-1") if isinstance(cell, bytes) else cell
    if "e" not in text and "E" not in text:
        return None
    found = LONG_EXPONENT.match(text)
    if found is None:
        return None
    short = f"{found[1]}{_SAFE_EXPONENT}{text[found.end() :]}"
    return short.encode("latin-1") if isinstance(cell, bytes) else short


class LongExponentFound(Exception):  # noqa: N818 - a signal to the reader, never shown
    """The bytes a typed CSV read is about to parse hold a long exponent."""


# Every digit becomes 0, a letter other than `e` becomes x, everything else ends a cell.
_KEPT = {**dict.fromkeys(b"0123456789", b"0"), **dict.fromkeys(b"eE", b"e"), ord("."): b"."}
_LETTERS = frozenset(b"abcdfghijklmnopqrstuvwxyzABCDFGHIJKLMNOPQRSTUVWXYZ_")
_CLASSES = b"".join(_KEPT.get(b, b"x" if b in _LETTERS else b",") for b in range(256))
_DROPPED = b'+-"'  # a sign and a quote can stand inside the number's text
_EXPONENT = b"e" + b"0" * 10
_CELL_START = re.compile(rb",(?=[0.])0*(?:\.0*)?e0{10}")
_CARRY = 64


class LongExponentWatch:
    """Looks for a long exponent in the bytes of a CSV, piece by piece.

    `found` can be true for a file without one (leading zeros in an exponent), never false for a
    file that has one. The first test is a plain byte search, so an ordinary file costs little."""

    def __init__(self, delimiter: str = ",") -> None:
        marks = delimiter.encode()
        self._classes = bytes(0x2C if b in marks else c for b, c in enumerate(_CLASSES))
        self._dropped = bytes(b for b in _DROPPED if b not in marks)
        self._tail = b","
        self.found = False

    def note(self, piece: bytes) -> None:
        if self.found:
            return
        if b"e" not in self._tail and b"e" not in piece and b"E" not in piece:
            # No exponent here: only the end matters, as the start of a number cut by the piece.
            if len(piece) > 2 * _CARRY:
                self._tail, piece = b",", piece[-2 * _CARRY :]
        window = self._tail + piece.translate(self._classes, self._dropped)
        self.found = _EXPONENT in window and _CELL_START.search(window) is not None
        tail = window[-_CARRY:]
        cell = tail.find(b",")
        self._tail = tail[cell:] if cell >= 0 else b"," + tail

    def refuse(self, piece: bytes) -> None:
        """`note`, and stop the parser before it converts this piece."""
        self.note(piece)
        if self.found:
            raise LongExponentFound


__all__ = [
    "LONG_EXPONENT",
    "LongExponentFound",
    "LongExponentWatch",
    "shorten_exponent",
]
