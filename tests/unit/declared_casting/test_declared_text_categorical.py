"""A categorical (dictionary) Parquet column of strings is text: a declared text type takes it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.profile import build_lazy_source
from tests.acceptance._f06_support import column, config, run

_LABELS = ["north", "south", None, "north"] * 25


def _job(tmp_path: Path, strategy: str) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    table = pa.table({"region": pa.array(_LABELS, pa.string()).dictionary_encode()})
    path = tmp_path / "t.parquet"
    pq.write_table(table, path)
    extra: dict[str, Any] = {"namespace": "region"} if strategy == "hash" else {}
    declared = column(
        "region",
        strategy,
        logical_type="string",
        parse_format={"id": "string/exact/v1"},
        **extra,
    )
    raw = config([declared], source_path=str(path), table="t")
    raw["sources"]["t"] = {"type": "file", "format": "parquet", "path": str(path)}
    raw["targets"]["t"] = {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
    assert pa.types.is_dictionary(pq.read_table(path).schema.field("region").type)
    return raw, {"t": pq.read_table(path)}


@pytest.mark.parametrize("strategy", ["passthrough", "hash"])
@pytest.mark.parametrize("source", ["resident", "lazy"])
@pytest.mark.parametrize("lane", ["full_frame", "chunked"])
def test_a_categorical_column_is_cast_as_text(
    tmp_path: Path, strategy: str, source: str, lane: str
) -> None:
    raw, sources = _job(tmp_path, strategy)
    if source == "lazy":
        sources = {"t": build_lazy_source("t", raw["sources"]["t"])}
    kwargs: dict[str, Any] = {"auto_chunk_threshold_rows": 10} if lane == "chunked" else {}
    got = run(raw, sources, **kwargs).outputs["t"].column("region").to_pylist()

    assert [value is None for value in got] == [value is None for value in _LABELS]
    if strategy == "passthrough":
        assert got == _LABELS
    else:
        assert got[0] == got[3] and got[0] != got[1]
