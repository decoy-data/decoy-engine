"""A categorical (dictionary) column of strings is text: a declared type reads it as it reads the
same strings in a plain text column. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine._arrow_types import holds_text
from decoy_engine.profile import build_lazy_source
from tests.acceptance._f06_support import INT64, column, config, run
from tests.native._chunked_entry_support import NEEDS_COMPANION

# Two batches with different dictionaries, a missing value in each, and a cell that will not parse.
_CASES = {
    "string": (
        {"id": "string/exact/v1"},
        ["north", "south", None, "north"],
        ["east", None, "west", "east"],
    ),
    "integer": (INT64, ["1", "2", None, "x"], ["30", None, "40", "30"]),
    "date": (
        {"id": "date/iso8601/v1"},
        ["2026-01-02", "2026-03-04", None, "x"],
        ["2027-05-06", None, "2027-07-08", "2027-05-06"],
    ),
}
_REPEAT = 25


def _job(tmp_path: Path, logical: str, strategy: str, encoded: bool) -> tuple[Any, dict[str, Any]]:
    parse, first, second = _CASES[logical]
    batches = [pa.array(cells * _REPEAT, pa.string()) for cells in (first, second)]
    if encoded:
        batches = [batch.dictionary_encode() for batch in batches]
    table = pa.table({"value": pa.chunked_array(batches)})
    folder = tmp_path / ("dict" if encoded else "plain")
    folder.mkdir()
    path = folder / "t.parquet"
    pq.write_table(table, path, row_group_size=len(first) * _REPEAT)
    extra: dict[str, Any] = {"namespace": "value"} if strategy == "hash" else {}
    declared = column(
        "value",
        strategy,
        logical_type=logical,
        parse_format=parse,
        error_policy="null",
        **extra,
    )
    raw = config([declared], source_path=str(path), table="t")
    raw["sources"]["t"] = {"type": "file", "format": "parquet", "path": str(path)}
    raw["targets"]["t"] = {"type": "file", "format": "parquet", "path": str(folder / "o.parquet")}
    read = pq.read_table(path)
    assert pa.types.is_dictionary(read.schema.field("value").type) is encoded
    return raw, {"t": read}


def _outcome(result: Any) -> tuple[Any, ...]:
    out = result.outputs["t"]
    emptied = sorted(
        (w.code, tuple(sorted(w.detail.items())))
        for w in result.warnings
        if w.code == "cells_emptied"
    )
    execution = result.quality_metrics["execution"]
    ran = {
        key: result.quality_metrics.get(key)
        for key in ("chunked_route", "full_frame_backends", "unified_slice_activation")
    }
    backends = sorted(
        str(c.get("executed_backend"))
        for block in ran.values()
        if isinstance(block, dict)
        for c in (block.get("columns") or block.get("nodes", {}).values())
    )
    return (
        out.schema.field("value").type,
        out.column("value").to_pylist(),
        emptied,
        execution["execution_mode"],
        backends,
    )


def _both(tmp_path: Path, logical: str, strategy: str, source: str, lane: str) -> list[Any]:
    found = []
    for encoded in (False, True):
        raw, sources = _job(tmp_path, logical, strategy, encoded)
        if source == "lazy":
            sources = {"t": build_lazy_source("t", raw["sources"]["t"])}
        kwargs: dict[str, Any] = {"auto_chunk_threshold_rows": 10} if lane == "chunked" else {}
        found.append(_outcome(run(raw, sources, **kwargs)))
    return found


@pytest.mark.parametrize("logical", list(_CASES))
@pytest.mark.parametrize("strategy", ["passthrough", "hash"])
@pytest.mark.parametrize("source", ["resident", "lazy"])
@pytest.mark.parametrize("lane", ["full_frame", "chunked"])
def test_a_categorical_column_reads_like_its_plain_text_twin(
    tmp_path: Path, logical: str, strategy: str, source: str, lane: str
) -> None:
    if logical == "date" and strategy == "hash":
        pytest.skip("a typed date is not hashed")
    plain, categorical = _both(tmp_path, logical, strategy, source, lane)

    assert categorical == plain
    assert any(value is not None for value in categorical[1])


@NEEDS_COMPANION
@pytest.mark.parametrize("lane", ["full_frame", "chunked"])
def test_the_twins_agree_on_the_native_way(tmp_path: Path, lane: str) -> None:
    plain, categorical = _both(tmp_path, "string", "hash", "resident", lane)

    assert categorical == plain
    assert "rust_companion" in categorical[4]


@pytest.mark.parametrize("writer", ["pyarrow", "pandas"])
def test_a_written_categorical_never_has_a_missing_value_in_its_dictionary(
    tmp_path: Path, writer: str
) -> None:
    cells = ["a", None, "b", "a"]
    path = tmp_path / "t.parquet"
    if writer == "pyarrow":
        pq.write_table(pa.table({"x": pa.array(cells).dictionary_encode()}), path)
    else:
        pd.DataFrame({"x": pd.Categorical(cells)}).to_parquet(path, index=False)
    read = pq.read_table(path).column("x")

    assert pa.types.is_dictionary(read.type)
    assert all(chunk.dictionary.null_count == 0 for chunk in read.chunks)
    assert read.null_count == 1


@pytest.mark.parametrize(
    ("kind", "is_text_column"),
    [
        (pa.string(), True),
        (pa.large_string(), True),
        (pa.dictionary(pa.int32(), pa.string()), True),
        (pa.dictionary(pa.int32(), pa.large_string()), True),
        (pa.dictionary(pa.int32(), pa.int64()), False),
        (pa.dictionary(pa.int32(), pa.binary()), False),
        (pa.int64(), False),
    ],
)
def test_text_is_plain_or_dictionary_encoded_text(kind: pa.DataType, is_text_column: bool) -> None:
    assert holds_text(kind) is is_text_column
