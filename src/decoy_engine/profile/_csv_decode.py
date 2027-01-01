"""What a failed CSV read says: one coded, value-free refusal per fault, never the library's own
text, which can quote the bytes it choked on. A fault is judged from the read that met it (the codec
it unpacked, and whether its records ended inside quotes), never by reading the file again. What the
read cannot name stays what it is; a decoder failure it cannot name is the general refusal.

`_read_csv_rows` applies it at the one file-read boundary, so the resident reader, a direct read
and the lazy backend refuse the same way. `is_decoder_failure` is also handed to the file-access
adapter as its `decoder_passthrough`, so a strict policy cannot replace the decoder's type before it is seen.
The codec read from a declared file name lives here too.
"""

from __future__ import annotations

import contextlib
import lzma
import os
import sys
import tarfile
import zipfile
import zlib
from collections.abc import Callable
from functools import partial, wraps
from typing import TYPE_CHECKING, Any, TypeVar, cast

import pandas as pd
from pandas.io.common import get_handle, infer_compression

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError, name_repr, name_text
from decoy_engine.errors import PipelineValidationError
from decoy_engine.io.csv_widths import TWO_MARKS
from decoy_engine.validation_result import CODES

if TYPE_CHECKING:
    from collections.abc import Iterator

# What a decoder raises on bad bytes: invalid UTF-8, or a damaged or truncated gzip, bzip2, xz, zip
# or tar stream. Each one's text can quote the bytes. An `OSError` with no errno is a decoder's
# (`BadGzipFile`, bzip2's "Invalid data stream"); one with an errno is the disk (full, no memory,
# missing file) and keeps its own class.
_DECODER_ERRORS = (
    UnicodeDecodeError,
    EOFError,
    zlib.error,
    lzma.LZMAError,
    zipfile.BadZipFile,
    tarfile.TarError,
)


def is_decoder_failure(exc: Exception) -> bool:
    if isinstance(exc, _DECODER_ERRORS) or (isinstance(exc, OSError) and exc.errno is None):
        return True
    # zstd is an optional backend: pandas can only have raised its error if it imported it.
    backend = sys.modules.get("zstandard")
    zstd_error = getattr(backend, "ZstdError", None)
    return isinstance(zstd_error, type) and isinstance(exc, zstd_error)


def _decode_refusal(table: str) -> ExecutionError:
    """The one value-free refusal for a source that cannot be decoded. Build and raise it after
    the `except` that caught the decoder error closes, so nothing is chained."""
    return ExecutionError(
        code=reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE,
        message=f"the source of table {name_repr(table)} could not be decoded.",
    )


_C = TypeVar("_C")
_T = TypeVar("_T")

# What a caller can name of a failed read: its typed refusal, or None.
Typed = Callable[[Exception], Exception | None]


def _replacement(table: str, exc: Exception, typed: Typed) -> Exception | None:
    """What leaves in place of `exc`: its typed refusal, or the general one for a decoder failure
    the read cannot name. None: `exc` leaves as it is."""
    refusal = typed(exc)
    if refusal is None and is_decoder_failure(exc):
        return _decode_refusal(table)
    return refusal


def refusing(
    table: str, call: Callable[[], pd.DataFrame | Iterator[pd.DataFrame]], typed: Typed
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """`call()` (one frame or an iterator of chunks) with a failure at the call or on any chunk
    step replaced by the coded refusal. The new error is raised after the handler, unchained."""
    try:
        result = call()
    except Exception as exc:
        refusal = _replacement(table, exc, typed)
        if refusal is None:
            raise
    else:
        return result if isinstance(result, pd.DataFrame) else translating(table, result, typed)
    raise refusal


def translating(table: str, chunks: Iterator[pd.DataFrame], typed: Typed) -> Iterator[pd.DataFrame]:
    """`chunks`, with a failure on any step replaced by the coded refusal. Closes `chunks` on
    every exit."""
    refusal: Exception | None = None
    try:
        yield from chunks
    except Exception as exc:
        refusal = _replacement(table, exc, typed)
        if refusal is None:
            raise
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            close()
    if refusal is not None:
        raise refusal


# The refusals that say a record did not parse: past a sample, they show that a row exists.
UNPARSED_ROW = (
    CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
    CODES.SOURCE_FILE_UNTERMINATED_QUOTE,
    CODES.SOURCE_FILE_NOT_UTF8,
)

# `_csv_reader.source_refusal`: the one constructor of a CSV source refusal.
Refuse = Callable[[str, str, str], PipelineValidationError]


class ReadFacts:
    """What one read knows about its file: the codec it unpacks and where its records ended."""

    widths: Any = None  # the record check of the read, set when the read makes one
    whole = True  # False for a read of a first range of an object, which cannot say it is empty

    def __init__(self, codec: str | None) -> None:
        self.codec = codec

    @property
    def open_quote(self) -> bool:
        return bool(getattr(self.widths, "open_at_end", False))


def empty_refusal(refuse: Refuse, table: str) -> PipelineValidationError:
    return refuse(CODES.SOURCE_FILE_EMPTY, table, "is empty, with no data rows")


def archive_refusal(refuse: Refuse, table: str) -> PipelineValidationError:
    detail = "is damaged, cut short or holds more than one file; make the file again"
    return refuse(CODES.SOURCE_FILE_DAMAGED_COMPRESSED, table, detail)


def open_quote_refusal(refuse: Refuse, table: str) -> PipelineValidationError:
    detail = "has a quoted field with no closing quote; add the quote"
    return refuse(CODES.SOURCE_FILE_UNTERMINATED_QUOTE, table, detail)


def width_refusal(refuse: Refuse, table: str, detail: str) -> PipelineValidationError:
    """The refusal for what the width check of a headed or headerless read found."""
    code = CODES.SOURCE_FILE_COLUMN_COUNT_MISMATCH
    if detail == TWO_MARKS:
        code = reasons.runtime.CSV_MALFORMED
    return refuse(code, table, detail)


def typed_fault(
    refuse: Refuse, table: str, facts: ReadFacts, exc: Exception
) -> PipelineValidationError | None:
    """The typed refusal for what a read raised, or None when the read cannot say what it was."""
    if isinstance(exc, UnicodeDecodeError):
        detail = "is not UTF-8 text; save it as UTF-8"
        return refuse(CODES.SOURCE_FILE_NOT_UTF8, table, detail)
    if isinstance(exc, pd.errors.EmptyDataError):
        return empty_refusal(refuse, table) if facts.whole else None
    if isinstance(exc, pd.errors.ParserError) and facts.open_quote:
        return open_quote_refusal(refuse, table)
    # An `OSError` with no errno says nothing of where it came from: the guard marks its own.
    unpacking = facts.codec is not None and type(exc) is not OSError and is_decoder_failure(exc)
    if unpacking:
        return archive_refusal(refuse, table)
    return None


def stream_fault(
    refuse: Refuse, table: str, widths: Any, *, whole: bool = True
) -> Callable[[Exception], PipelineValidationError | None]:
    """`typed_fault` for a read of a stream that is never unpacked (a cloud object)."""
    facts = ReadFacts(None)
    facts.widths, facts.whole = widths, whole
    return partial(typed_fault, refuse, table, facts)


def named_read(call: Callable[[], _T], typed: Typed) -> _T:
    """`call()`, with a failure `typed` can name replaced by its refusal, unchained."""
    try:
        return call()
    except Exception as exc:
        refusal = typed(exc)
        if refusal is None:
            raise
    raise refusal


class FromArchive:
    """The unpacked stream of a source: an `OSError` without errno that reading it raises is the
    decompressor's own, and leaves as `refusal`."""

    def __init__(self, stream: Any, refusal: Callable[[], Exception]) -> None:
        self._stream = stream
        self._refusal = refusal

    def read(self, size: int = -1) -> bytes:
        try:
            return cast("bytes", self._stream.read(size))
        except OSError as exc:
            if exc.errno is not None:
                raise
        raise self._refusal()

    def close(self) -> None:
        self._stream.close()


def names_its_table(source_class: type[_C]) -> type[_C]:
    """For a cloud CSV source: a refusal's `.table` is the source's table, or empty when it has
    none. The text of such a refusal names the provider, which is no table."""

    def about(read: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(read)
        def call(self: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                return read(self, *args, **kwargs)
            except PipelineValidationError as exc:
                exc.table = None if self._table is None else name_text(self._table)
                raise

        return call

    for name in ("row_count", "schema", "sample_frame", "to_frame"):
        setattr(source_class, name, about(getattr(source_class, name)))
    return source_class


def csv_compression(path: str | os.PathLike[str]) -> str | None:
    """The one place the codec is read from a declared file name (pandas' own rule)."""
    return infer_compression(os.fspath(path), "infer")


def csv_is_compressed(path: str | os.PathLike[str]) -> bool:
    """What pandas infers from the name of `path` (`compression="infer"`): True when its
    suffix names a compression format.

    Taken from pandas' own inference, so a pandas upgrade changes the answer with it. It looks at
    the name only and opens nothing. It does not decide how a read decompresses: `read_csv_source`
    takes the codec from the declared name and passes it on, so a rooted file policy (which hands
    pandas a descriptor path with no suffix) still reads a compressed file."""
    return csv_compression(path) is not None


@contextlib.contextmanager
def decompressed(raw: Any, compression: str | None) -> Iterator[Any]:
    """`raw` as plain bytes: through pandas' own decompressor when the format is named."""
    if compression in (None, "infer"):
        yield raw
        return
    with get_handle(raw, "rb", compression=compression, is_text=False) as handles:
        yield handles.handle
