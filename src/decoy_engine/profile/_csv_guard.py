"""The file-handle view of the CSV byte guard.

`GuardedHandle` wraps a policy-issued `FileHandle` so the parser reads the decompressed file
through `GuardedBytes`, which refuses a NUL byte and a lone CR. The rule itself lives in
`decoy_engine.io.csv_bytes`, shared with the cloud and Arrow readers. With a header the same stream
counts the fields of each record (`io.csv_widths`).
"""

from __future__ import annotations

import contextlib
import io
import os
from collections.abc import Callable
from typing import Any, BinaryIO, TextIO

from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess import FileHandle
from decoy_engine.io.csv_bytes import GuardedBytes, PieceCheck, Refusal, Watch
from decoy_engine.profile._csv_decode import (
    csv_compression,
    decompressed,
    is_decoder_failure,
    source_refusal,
)
from decoy_engine.validation_result import CODES

_BYTE_CODES = (
    CODES.SOURCE_FILE_NUL_BYTE,
    CODES.SOURCE_FILE_LONE_CR,
    CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
)


_NUL_DETAIL = "contains a NUL byte, which is not valid in a text delimited file"
_LONE_CR_DETAIL = "contains a lone carriage return (only LF and CRLF line endings are supported)"


def byte_refusals(table: str) -> tuple[Refusal, Refusal]:
    """The one mapping of the byte guard's two refusals to codes: (NUL, lone CR)."""
    return (
        lambda: source_refusal(CODES.SOURCE_FILE_NUL_BYTE, table, _NUL_DETAIL),
        lambda: source_refusal(CODES.SOURCE_FILE_LONE_CR, table, _LONE_CR_DETAIL),
    )


def is_byte_refusal(exc: Exception) -> bool:
    """True for the refusals of the guarded stream, which must cross a strict policy unchanged."""
    return isinstance(exc, PipelineValidationError) and exc.code in _BYTE_CODES


def passes_through(
    *, headed: bool, typed_fault: Callable[[Exception], object] | None
) -> Callable[[Exception], bool] | None:
    """What a strict policy lets through unchanged: the byte refusals of a guarded (headed) read,
    and, when the caller turns failures into coded refusals (`typed_fault` names one), the
    decoder failures and every error it can name."""
    if typed_fault is None:
        return is_byte_refusal if headed else None
    return lambda exc: (
        is_decoder_failure(exc) or typed_fault(exc) is not None or (headed and is_byte_refusal(exc))
    )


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
        watch: Watch | None = None,
        check: PieceCheck | None = None,
    ) -> None:
        self._open_handle = open_handle
        self._compression = compression
        self._on_nul = on_nul
        self._on_lone_cr = on_lone_cr
        self._watch = watch
        self._check = check
        self._stack = contextlib.ExitStack()
        self._inner: FileHandle | None = None
        self.codec: str | None = None  # what the read unpacked, once it has started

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
        self.codec = None if codec == "infer" else codec  # set first: unpacking can fail
        plain: BinaryIO = self._stack.enter_context(decompressed(raw, codec))
        return plain

    def library_path(self) -> Any:
        """The guarded stream: the parser reads this instead of the file."""
        return GuardedBytes(self._plain, self._on_nul, self._on_lone_cr, self._watch, self._check)

    def text(self, encoding: str) -> TextIO:
        """The guarded stream as text with newlines untranslated, for a record scan."""
        return io.TextIOWrapper(self.library_path(), encoding=encoding, newline="")

    def stat(self) -> os.stat_result:
        return self._handle.stat()


__all__ = ["GuardedBytes", "GuardedHandle", "Refusal", "is_byte_refusal", "passes_through"]
