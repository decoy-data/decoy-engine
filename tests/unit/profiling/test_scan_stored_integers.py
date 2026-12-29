"""A Parquet integer column with a null is scanned as whole numbers, whatever pandas makes of it.

Plain Arrow writes no pandas metadata, so pandas reads such a column as floats and rounds past 2^53.
The file's schema says what is stored. All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling.starter import NoteKind

ROWS = 200
COLUMNS: dict[str, list[int]] = {
    "ssn": [123450000 + 1111 * i for i in range(1, ROWS + 1)],
    "zip": [10001 + 7 * i for i in range(ROWS)],
    "customer_id": [100000 + 7 * i for i in range(ROWS)],
    "big_ref": [2**53 + 1 + 2 * i for i in range(ROWS)],
}
MODES: list[dict[str, Any]] = [
    {"sample_rows": 150},
    {"sample_rows": None},
    {"sample_rows": 150, "strategy": "random"},
]


def _holed(values: list[int]) -> list[int | None]:
    return [*values[:7], None, *values[8:]]


def _write(root: Path, name: str, columns: dict[str, pa.Array]) -> tuple[pa.Table, dict[str, Any]]:
    table = pa.table(columns)
    assert table.schema.metadata is None
    pq.write_table(table, root / f"{name}.parquet")
    source = {"type": "file", "format": "parquet", "path": str(root / f"{name}.parquet")}
    return table, {"t": source}


@pytest.mark.parametrize("mode", MODES, ids=["head", "whole", "random"])
def test_a_null_changes_no_type_kind_or_rule(tmp_path: Path, mode: dict[str, Any]) -> None:
    _, full = _write(tmp_path, "full", {c: pa.array(v, pa.int64()) for c, v in COLUMNS.items()})
    _, holed = _write(
        tmp_path, "holed", {c: pa.array(_holed(v), pa.int64()) for c, v in COLUMNS.items()}
    )
    a, b = scan_sources(full, **mode), scan_sources(holed, **mode)
    for x, y in zip(a.tables[0].profile.fields, b.tables[0].profile.fields, strict=True):
        assert (y.inferred_type, y.is_likely_unique) == ("integer", True), y.name
        assert y.distinct_count == y.row_count - y.null_count, y.name
        assert [m.detector_id for m in x.detector_matches or []] == [
            m.detector_id for m in y.detector_matches or []
        ]
    one, two = starter_config(a), starter_config(b)
    assert two.config["tables"] == one.config["tables"]
    rules = {c["name"]: c["strategy"] for c in two.config["tables"][0]["columns"]}
    assert rules == {
        "ssn": "hash",
        "zip": "geo_generalize",
        "customer_id": "hash",
        "big_ref": "hash",
    }
    assert not [r for r in two.reasons.values() if NoteKind.STORED_DECIMAL in r.kinds]

    assert two.config["sources"]["t"]["read_as_text"] == ["ssn", "customer_id", "big_ref"]

    config = PipelineConfig.model_validate(two.config).model_dump()
    lazy = build_lazy_source("t", config["sources"]["t"])
    out = run_pipeline(config, sources={"t": lazy}, engine_version="test").outputs["t"]
    for name in COLUMNS:
        cells = out.column(name).to_pylist()
        assert cells[7] in (None, "")  # the ZIP rule writes an empty text
        assert not {str(v) for v in COLUMNS[name]} & {str(v) for v in cells}


@pytest.mark.parametrize("mode", MODES, ids=["head", "whole", "random"])
@pytest.mark.parametrize("dtype", [pa.int64(), pa.uint64()], ids=str)
def test_digits_past_two_to_the_53_are_exact(
    tmp_path: Path, mode: dict[str, Any], dtype: pa.DataType
) -> None:
    values = COLUMNS["big_ref"]
    _, source = _write(tmp_path, "t", {"big_ref": pa.array(_holed(values), dtype)})
    field = scan_sources(source, **mode).tables[0].profile.fields[0]
    assert {int(field.min_value or 0), int(field.max_value or 0)} <= set(values)


@pytest.mark.parametrize("dtype", [pa.float32(), pa.float64()], ids=str)
def test_only_a_float_file_type_is_stored_as_decimals(tmp_path: Path, dtype: pa.DataType) -> None:
    _, source = _write(tmp_path, "t", {"zip": pa.array(_holed(COLUMNS["zip"]), dtype)})
    result = starter_config(scan_sources(source))
    assert NoteKind.STORED_DECIMAL in result.reasons[("t", "zip")].kinds
