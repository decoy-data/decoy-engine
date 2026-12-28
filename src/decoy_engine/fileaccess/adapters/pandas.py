"""pandas adapter: CSV and Parquet reads over a policy-issued file handle.

A CSV read never makes row labels from the file (`index_col=False`). By default pandas takes the
first fields as labels when a record has more fields than the header, and every value moves."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pandas as pd

from decoy_engine.fileaccess._errors import guarded_iter, guarded_with_parser_errors
from decoy_engine.fileaccess._types import FileHandle

# The pandas failures of a malformed file. Their text can name a cell, so only a caller that
# replaces it with its own value-free refusal may receive them (the `*_parser_errors` reads).
PARSER_ERRORS: tuple[type[Exception], ...] = (pd.errors.EmptyDataError, pd.errors.ParserError)


def _strict(handle: FileHandle) -> bool:
    return bool(getattr(handle, "strict", True))


def read_csv(
    handle: FileHandle,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
    **kwargs: Any,
) -> pd.DataFrame:
    return guarded_with_parser_errors(
        handle.display,
        _strict(handle),
        (),
        pd.read_csv,
        handle.library_path(),
        index_col=False,
        decoder_passthrough=decoder_passthrough,
        **kwargs,
    )


def read_csv_chunks(
    handle: FileHandle,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
    **kwargs: Any,
) -> Iterator[pd.DataFrame]:
    """`read_csv(chunksize=...)`, the call and each step guarded under a strict handle.

    The one sanctioned chunked pandas read on a policy handle (as `iter_batches` is for Arrow).
    `decoder_passthrough` lets a caller that replaces a decoder failure with its own coded refusal receive
    it, at the call and on each step (see `guarded_with_parser_errors`).
    """
    reader = read_csv(handle, decoder_passthrough=decoder_passthrough, **kwargs)
    return guarded_iter(
        handle.display, _strict(handle), reader, decoder_passthrough=decoder_passthrough
    )


def read_csv_parser_errors(
    handle: FileHandle,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
    **kwargs: Any,
) -> pd.DataFrame:
    """`read_csv` that lets `PARSER_ERRORS` through a strict policy. The caller must sanitize."""
    return guarded_with_parser_errors(
        handle.display,
        _strict(handle),
        PARSER_ERRORS,
        pd.read_csv,
        handle.library_path(),
        index_col=False,
        decoder_passthrough=decoder_passthrough,
        **kwargs,
    )


def read_csv_chunks_parser_errors(
    handle: FileHandle,
    *,
    decoder_passthrough: Callable[[Exception], bool] | None = None,
    **kwargs: Any,
) -> Iterator[pd.DataFrame]:
    """`read_csv_chunks` that lets `PARSER_ERRORS` through at the call and on each step."""
    reader = read_csv_parser_errors(handle, decoder_passthrough=decoder_passthrough, **kwargs)
    return guarded_iter(
        handle.display,
        _strict(handle),
        reader,
        PARSER_ERRORS,
        decoder_passthrough=decoder_passthrough,
    )
