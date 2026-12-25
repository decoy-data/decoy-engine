"""The two readers, each turned into the same result shape.

The old side is `read_csv_source` with `dtype=str`; `_batch` is this harness's own copy of the
lines `profile/_lazy_csv.py` turns a frame into a batch with, and `lazy_outcome` runs the
unchanged `CsvLazySource` to show the oracle has not drifted from it.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine import errors
from decoy_engine.config._csv_dialect import CsvDialect
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_text
from decoy_engine.io.bounded_reader import (
    PANDAS_DEFAULT_NA_VALUES,
    CsvMalformed,
    CsvRecordExceedsMaxRowBytes,
)
from decoy_engine.profile._csv_decode import is_decoder_failure, translating
from decoy_engine.profile._csv_reader import read_csv_source
from decoy_engine.profile._lazy_csv import CsvLazySource


@dataclass(frozen=True)
class Dialect:
    delimiter: str = ","
    names: tuple[str, ...] | None = None  # None: the file has a header


@dataclass(frozen=True)
class Read:
    """Names, the cells column by column and the list of batch sizes."""

    names: tuple[str, ...]
    columns: tuple[tuple[str | None, ...], ...]
    sizes: tuple[int, ...]


@dataclass(frozen=True)
class Refused:
    """`code` is the registered code, or the exception name where the old reader has none."""

    code: str


def _batch(frame: pd.DataFrame, schema: pa.Schema) -> pa.RecordBatch:
    return pa.RecordBatch.from_arrays(
        [pa.array(frame[name], type=pa.string(), from_pandas=True) for name in schema.names],
        schema=schema,
    )


def _schema(names: list[str]) -> pa.Schema:
    return pa.schema([pa.field(name, pa.string()) for name in names])


def _result(batches: list[pa.RecordBatch], names: list[str]) -> Read:
    for batch in batches:
        assert all(f.type == pa.string() for f in batch.schema), batch.schema
    columns: list[list[str | None]] = [[] for _ in names]
    for batch in batches:
        assert batch.schema.names == names
        for index, column in enumerate(batch.columns):
            columns[index] += column.to_pylist()
    return Read(tuple(names), tuple(map(tuple, columns)), tuple(b.num_rows for b in batches))


def _csv_dialect(dialect: Dialect) -> CsvDialect:
    if dialect.names is None:
        return CsvDialect(delimiter=dialect.delimiter)
    return CsvDialect(
        delimiter=dialect.delimiter, has_header=False, column_names=list(dialect.names)
    )


def old_outcome(
    path: Path, dialect: Dialect, batch_rows: int, columns: list[str] | None = None
) -> Read | Refused:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            frames = read_csv_source(
                path,
                _csv_dialect(dialect),
                table="t",
                dtype=str,
                chunksize=batch_rows,
                columns=columns,
            )
            batches, names = [], columns
            for frame in frames:
                names = columns if columns is not None else [str(c) for c in frame.columns]
                batches.append(_batch(frame, _schema(list(names))))
            if names is None:  # no chunk at all: the header read names the columns
                head = read_csv_source(path, _csv_dialect(dialect), table="t", dtype=str, nrows=0)
                names = [str(c) for c in head.columns]
    except errors.PipelineValidationError as exc:
        return Refused(exc.code)
    except Exception as exc:
        return Refused(type(exc).__name__)
    return _result(batches, list(names))


def lazy_outcome(
    path: Path, dialect: Dialect, batch_rows: int, columns: list[str] | None = None
) -> Read | Refused:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            source = CsvLazySource(path, dialect=_csv_dialect(dialect), table="t")
            names = columns if columns is not None else source.preflight().names
            batches = list(source.iter_batches(batch_rows, columns=columns))
    except errors.PipelineValidationError as exc:
        return Refused(exc.code)
    except Exception as exc:
        return Refused(type(exc).__name__)
    return _result(batches, list(names))


def new_outcome(
    data: bytes,
    dialect: Dialect,
    batch_rows: int,
    *,
    block_bytes: int = csv_text.DEFAULT_BLOCK_BYTES,
    codec: str | None = None,
    columns: list[str] | None = None,
) -> Read | Refused:
    try:
        read = csv_text.CsvTextRead(
            delimiter=dialect.delimiter,
            column_names=dialect.names,
            null_values=PANDAS_DEFAULT_NA_VALUES,
            columns=None if columns is None else tuple(columns),
            codec=codec,
            block_bytes=block_bytes,
        )
    except ValueError:
        return Refused("delimiter")

    def open_handle() -> Any:
        return MemoryHandle(data, "source.path")

    try:
        reader = csv_text.read_csv_text(
            open_handle,
            read,
            table="t",
            batch_rows=batch_rows,
            decoder_failure=is_decoder_failure,
        )
        batches = list(translating("t", reader))  # type: ignore[arg-type]
    except CsvMalformed as exc:
        return Refused(f"{exc.code}:{exc.detail['cause']}")
    except CsvRecordExceedsMaxRowBytes as exc:
        return Refused(exc.code)
    except errors.PipelineValidationError as exc:
        return Refused(exc.code)
    except Exception as exc:
        return Refused(getattr(exc, "code", type(exc).__name__))
    assert batches, "an accepted file gives at least one batch"
    return _result(batches, batches[0].schema.names)
