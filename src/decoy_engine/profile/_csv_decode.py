"""What a failed CSV read says: one coded, value-free refusal per fault, with the table, never the
library's own text, which can quote the bytes it choked on. The fault is judged from the read that
met it (its codec, and whether its records ended inside quotes), never by reading again.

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
from typing import TYPE_CHECKING, Any, TypeVar

import pandas as pd
from pandas.io.common import get_handle, infer_compression

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError, name_repr
from decoy_engine.errors import PipelineValidationError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

_T = TypeVar("_T")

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


class ReadFacts:
    """What one read found out about its file, from the objects that did the reading."""

    handle: Any = None  # the guarded handle of the read, which knows the codec it unpacked
    widths: Any = None  # the record check of the read, which knows where the records ended

    @property
    def codec(self) -> str | None:
        return getattr(self.handle, "codec", None)

    @property
    def open_quote(self) -> bool:
        return bool(getattr(self.widths, "open_at_end", False))


def source_refusal(code: str, table: str, detail: str) -> PipelineValidationError:
    """The one constructor of the CSV source refusals: coded, names the table, no value."""
    return PipelineValidationError(f"{code}: source {table} {detail}", code=code, table=table)


def open_quote_refusal(table: str) -> PipelineValidationError:
    return source_refusal(
        reasons.config.SOURCE_FILE_UNTERMINATED_QUOTE,
        table,
        "has a quoted field with no closing quote; add the quote",
    )


def empty_refusal(table: str) -> PipelineValidationError:
    return source_refusal(reasons.config.SOURCE_FILE_EMPTY, table, "holds no data")


def source_fault(table: str, exc: Exception, facts: ReadFacts) -> PipelineValidationError | None:
    """The typed refusal for what a read raised, or None when the read cannot say what it was."""
    if isinstance(exc, UnicodeDecodeError):
        code = reasons.config.SOURCE_FILE_NOT_UTF8
        return source_refusal(code, table, "is not UTF-8 text; save it as UTF-8")
    if isinstance(exc, pd.errors.EmptyDataError):
        return empty_refusal(table)
    if isinstance(exc, pd.errors.ParserError) and facts.open_quote:
        return open_quote_refusal(table)
    if facts.codec is not None and is_decoder_failure(exc):
        code = reasons.config.SOURCE_FILE_DAMAGED_COMPRESSED
        return source_refusal(code, table, "is damaged or cut short; make the file again")
    return None


def unreadable_refusal(table: str, expected: int) -> PipelineValidationError:
    return source_refusal(
        reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
        table,
        f"could not be read against its {expected} declared column_names",
    )


def named_frame(frame: pd.DataFrame, names: list[str], table: str) -> pd.DataFrame:
    """Assign the declared names; backstop for a parser/scan disagreement on field count.

    `names` are the names of the columns the read kept, in file order."""
    if frame.shape[1] != len(names):
        raise source_refusal(
            reasons.config.SOURCE_FILE_COLUMN_COUNT_MISMATCH,
            table,
            f"parsed to {frame.shape[1]} columns against its {len(names)} declared column_names",
        )
    frame.columns = names
    return frame


def _decode_refusal(table: str) -> ExecutionError:
    """The one value-free refusal for a source that cannot be decoded. Build and raise it after
    the `except` that caught the decoder error closes, so nothing is chained."""
    return ExecutionError(
        code=reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE,
        message=f"the source of table {name_repr(table)} could not be decoded.",
    )


def _replacement(table: str, exc: Exception, facts: ReadFacts) -> Exception | None:
    """What leaves in place of `exc`: its typed refusal, or the general one for a decoder failure
    the read cannot name. None: `exc` leaves as it is."""
    fault = source_fault(table, exc, facts)
    if fault is None and is_decoder_failure(exc):
        return _decode_refusal(table)
    return fault


def refusing(
    table: str,
    call: Callable[[], pd.DataFrame | Iterator[pd.DataFrame]],
    facts: ReadFacts,
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """`call()` (one frame or an iterator of chunks) with a failure at the call or on any chunk
    step replaced by the coded refusal. The new error is raised after the handler, unchained."""
    try:
        result = call()
    except Exception as exc:
        refusal = _replacement(table, exc, facts)
        if refusal is None:
            raise
    else:
        return result if isinstance(result, pd.DataFrame) else translating(table, result, facts)
    raise refusal


def translating(
    table: str, chunks: Iterator[pd.DataFrame], facts: ReadFacts
) -> Iterator[pd.DataFrame]:
    """`chunks`, with a failure on any step replaced by the coded refusal. Closes `chunks` on
    every exit."""
    refusal: Exception | None = None
    try:
        yield from chunks
    except Exception as exc:
        refusal = _replacement(table, exc, facts)
        if refusal is None:
            raise
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            close()
    if refusal is not None:
        raise refusal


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
