"""Shared helpers for the `io.csv_text` tests."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pyarrow as pa

from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_text
from decoy_engine.io.bounded_reader import PANDAS_DEFAULT_NA_VALUES

MARK_LINE = "\x1e\x1f\x1e\x1f\x1e\x1f\x1e\x1f"


def spec(**kw: Any) -> csv_text.CsvTextRead:
    kw.setdefault("delimiter", ",")
    kw.setdefault("column_names", None)
    kw.setdefault("null_values", PANDAS_DEFAULT_NA_VALUES)
    return csv_text.CsvTextRead(**kw)


def opener(data: bytes) -> Callable[[], MemoryHandle]:
    return lambda: MemoryHandle(data, "source.path")


def batches(data: bytes, batch_rows: int = 65_536, **kw: Any) -> list[pa.RecordBatch]:
    return list(csv_text.read_csv_text(opener(data), spec(**kw), table="t", batch_rows=batch_rows))


def table(data: bytes, **kw: Any) -> pa.Table:
    return pa.Table.from_batches(batches(data, **kw))


def rows(data: bytes, **kw: Any) -> list[tuple[str | None, ...]]:
    got = table(data, **kw)
    return list(zip(*(c.to_pylist() for c in got.columns), strict=True))


def names(data: bytes, **kw: Any) -> list[str]:
    return table(data, **kw).column_names
