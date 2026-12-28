"""Bounded source readers shared by every consumer (parity E2a).

`csv_bytes` refuses a NUL byte and a lone CR on every CSV read; `csv_framer` frames CSV
logical records by bytes before any parser sees them;
`bounded_reader` cuts Parquet and CSV sources into owned chunks within a
`ChunkBudget`. Credential handling, pricing and fingerprints stay with the
caller: these readers take a local path and a budget, nothing else.
"""

from decoy_engine.io import csv_framer
from decoy_engine.io._read_as_text import (
    check_handed_over,
    is_whole_number,
    open_text_parquet,
    read_text_table,
)
from decoy_engine.io.bounded_reader import (
    PANDAS_DEFAULT_NA_VALUES,
    BoundedReadError,
    ChunkBudget,
    CsvLoneCr,
    CsvMalformed,
    CsvNulByte,
    CsvRecordExceedsMaxRowBytes,
    RowExceedsMaxRowBytes,
    SourceDateTypeUnsupportedError,
    SourceDateUnrepresentableError,
    UnsupportedColumnType,
    csv_convert_options,
    cut_batch,
    iter_csv_chunks,
    iter_parquet_chunks,
    own_array,
)
from decoy_engine.io.csv_bytes import ByteVet, GuardedBytes, Refusal
from decoy_engine.io.source_dates import bind_date_read, check_source_dates, check_source_schema

__all__ = [
    "PANDAS_DEFAULT_NA_VALUES",
    "BoundedReadError",
    "ByteVet",
    "ChunkBudget",
    "CsvLoneCr",
    "CsvMalformed",
    "CsvNulByte",
    "CsvRecordExceedsMaxRowBytes",
    "GuardedBytes",
    "Refusal",
    "RowExceedsMaxRowBytes",
    "SourceDateTypeUnsupportedError",
    "SourceDateUnrepresentableError",
    "UnsupportedColumnType",
    "bind_date_read",
    "check_handed_over",
    "check_source_dates",
    "check_source_schema",
    "csv_convert_options",
    "csv_framer",
    "cut_batch",
    "is_whole_number",
    "iter_csv_chunks",
    "iter_parquet_chunks",
    "open_text_parquet",
    "own_array",
    "read_text_table",
]
