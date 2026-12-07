"""Fixtures for the chunk-carrying transport slice (TRS S1t).

The slice moves no bytes. Today's helper returns one array (or, past the int32 offset limit, the
chunks `pa.array` builds), so a consumer's multi-piece path cannot be reached with real data
below 2 GiB. `ChunkingHelper` is the stand-in for the S1b helper: it runs today's helper and
cuts the result into aligned pieces, so every consumer sees multi-piece output while the bytes
stay those of the real helper. `ceiling` lowers the one offset limit the consumers read.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine import _arrow_types
from decoy_engine.execution.native import _kernels_scalar

REAL_SPLICE = _kernels_scalar.splice_text_redact
REAL_TEXT_MASK = _kernels_scalar.native_text_mask


def REAL_TEXT_REDACT(array: Any, **kwargs: Any) -> pa.Array | pa.ChunkedArray:
    """The real helper's values, without its `ran` flag."""
    return REAL_SPLICE(array, **kwargs)[0]


def cut(values: pa.Array | pa.ChunkedArray, rows: int) -> pa.ChunkedArray:
    """`values` as consecutive pieces of at most `rows` rows; zero rows keep one empty piece."""
    flat = values.combine_chunks() if isinstance(values, pa.ChunkedArray) else values
    if len(flat) == 0:
        return pa.chunked_array([flat], type=flat.type)
    pieces = [flat.slice(start, rows) for start in range(0, len(flat), rows)]
    return pa.chunked_array(pieces, type=flat.type)


class ChunkingHelper:
    """Today's text_redact helper, its output cut into aligned `rows`-row pieces."""

    def __init__(self, rows: int) -> None:
        self.rows = rows
        self.calls: list[int] = []

    def __call__(self, array: Any, **kwargs: Any) -> tuple[pa.ChunkedArray, bool]:
        self.calls.append(len(array))
        values, ran = REAL_SPLICE(array, **kwargs)
        return cut(values, self.rows), ran


class ChunkingMaskHelper:
    """Today's text_mask helper, its output cut into aligned `rows`-row pieces."""

    def __init__(self, rows: int) -> None:
        self.rows = rows
        self.calls: list[int] = []

    def __call__(self, array: Any, **kwargs: Any) -> tuple[pa.ChunkedArray, dict[str, int], bool]:
        self.calls.append(len(array))
        out, notices, ran = REAL_TEXT_MASK(array, **kwargs)
        return cut(out, self.rows), notices, ran


def payload_bytes(column: pa.Array | pa.ChunkedArray) -> int:
    """UTF-8 payload bytes held by a string column (nulls count as zero)."""
    return int(pc.sum(pc.binary_length(column)).as_py() or 0)  # type: ignore[attr-defined, unused-ignore]


def chunks_of(column: pa.Array | pa.ChunkedArray) -> list[pa.Array]:
    return list(column.chunks) if isinstance(column, pa.ChunkedArray) else [column]


def ceiling(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """Lower the byte ceiling every consumer reads for a 32-bit string array."""
    monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", limit)


def attempt(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> tuple[Any, str | None]:
    """The call's result, or the type name of what it raised, so a refusal fails an assertion."""
    try:
        return fn(*args, **kwargs), None
    except Exception as exc:
        return None, type(exc).__name__
