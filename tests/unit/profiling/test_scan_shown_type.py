"""A saved scan calls a column by what it holds, also where pandas holds it as objects."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.profiling.scan_set import scan_set_to_dict, scan_sources


def _shown(source: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Per column, the word the saved scan shows and the type the profile decided."""
    scan = scan_sources({"t": source})
    (table,) = scan.tables
    fields = scan_set_to_dict(scan, detail=False)["tables"][0]["fields"]
    return (
        {f["name"]: f["dtype"] for f in fields},
        {f.name: f.inferred_type for f in table.profile.fields},
    )


def test_csv_text_with_an_empty_cell_is_shown_as_string(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_text("w,n\nalpha,1\n,2\nbeta,3\n")
    shown, decided = _shown(
        {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    )
    assert shown == {"w": "string", "n": "integer"}
    assert decided == {"w": "mixed", "n": "integer"}


@pytest.mark.parametrize(
    ("values", "kind", "word"),
    [
        ([Decimal("1.50"), None], pa.decimal128(10, 2), "decimal"),
        ([Decimal("1.50"), Decimal("2.00")], pa.decimal128(30, 2), "decimal"),
        (["a", None], pa.string(), "string"),
        ([True, None], pa.bool_(), "boolean"),
        ([b"a", None], pa.binary(), "mixed"),
    ],
)
def test_parquet_column_held_as_objects(
    tmp_path: Path, values: list[Any], kind: pa.DataType, word: str
) -> None:
    path = tmp_path / "a.parquet"
    pq.write_table(pa.table({"c": pa.array(values, kind)}), path)
    shown, decided = _shown({"type": "file", "format": "parquet", "path": str(path)})
    assert shown == {"c": word}
    assert decided == {"c": "mixed"}
