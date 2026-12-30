"""The typed `source_file.*` reason for a CSV read that failed.

The reason is judged from the read that met the fault (the codec it unpacked, and whether its
records ended inside quotes), never by reading the file again. A failure the read cannot name
stays what it is. The text never holds the library's own message, which can quote the file.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

import pandas as pd

from decoy_engine.errors import PipelineValidationError
from decoy_engine.profile._csv_decode import is_decoder_failure
from decoy_engine.validation_result import CODES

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

    def __init__(self, codec: str | None) -> None:
        self.codec = codec

    @property
    def open_quote(self) -> bool:
        return bool(getattr(self.widths, "open_at_end", False))


def empty_refusal(refuse: Refuse, table: str) -> PipelineValidationError:
    return refuse(CODES.SOURCE_FILE_EMPTY, table, "is empty, with no data rows")


def open_quote_refusal(refuse: Refuse, table: str) -> PipelineValidationError:
    detail = "has a quoted field with no closing quote; add the quote"
    return refuse(CODES.SOURCE_FILE_UNTERMINATED_QUOTE, table, detail)


def typed_fault(
    refuse: Refuse, table: str, facts: ReadFacts, exc: Exception
) -> PipelineValidationError | None:
    """The typed refusal for what a read raised, or None when the read cannot say what it was."""
    if isinstance(exc, UnicodeDecodeError):
        detail = "is not UTF-8 text; save it as UTF-8"
        return refuse(CODES.SOURCE_FILE_NOT_UTF8, table, detail)
    if isinstance(exc, pd.errors.EmptyDataError):
        return empty_refusal(refuse, table)
    if isinstance(exc, pd.errors.ParserError) and facts.open_quote:
        return open_quote_refusal(refuse, table)
    if facts.codec is not None and is_decoder_failure(exc):
        detail = "is damaged or cut short; make the file again"
        return refuse(CODES.SOURCE_FILE_DAMAGED_COMPRESSED, table, detail)
    return None


def stream_fault(
    refuse: Refuse, table: str, widths: Any
) -> Callable[[Exception], PipelineValidationError | None]:
    """`typed_fault` for a read of a stream that is never unpacked (a cloud object)."""
    facts = ReadFacts(None)
    facts.widths = widths
    return partial(typed_fault, refuse, table, facts)
