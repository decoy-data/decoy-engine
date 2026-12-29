"""Forms of a stored file that a cast could change: its row count, footer, size and row order."""

from __future__ import annotations

import json
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import fileaccess
from decoy_engine.fileaccess import FileRole
from decoy_engine.profile import LazySource
from decoy_engine.subset import SubsetSource, _inputs
from decoy_engine.subset._keys import RI
from tests.acceptance.read_as_text._job import run, validated

DECLARED = [(), ("k",)]


@pytest.mark.parametrize("declared", DECLARED)
def test_a_read_of_no_columns_keeps_the_row_count(declared: Any, tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"k": [1, 2, 3]}), path)
    table = LazySource(path, read_as_text=declared).to_table(columns=[])
    assert (table.num_columns, table.num_rows) == (0, 3)


def _legacy(table: pa.Table) -> pa.Table:
    """The footer as an older writer left it: no `field_name`, so a name or a place decides."""
    blob = json.loads(table.schema.metadata[b"pandas"])
    for entry in blob["columns"]:
        del entry["field_name"]
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def _same(table: pa.Table) -> pa.Table:
    return table


FRAME = pd.DataFrame(
    {"k": pd.array([7, 14, None], "Int64"), "n": pd.array([1, 2, 3], "Int64"), "z": list("abc")}
)
TEXT_K = FRAME.assign(k=["7", "14", None])
STORED_FRAMES: dict[str, pd.DataFrame] = {
    "column": FRAME,
    "number_index": FRAME.set_index("k"),
    "text_index": TEXT_K.set_index("k"),
    "one_of_two": FRAME.set_index(["k", "z"]),
    "last_of_two": FRAME.set_index(["z", "k"]),
}


@pytest.mark.parametrize("footer", [_same, _legacy])
@pytest.mark.parametrize("stored", STORED_FRAMES)
def test_the_pandas_footer_no_longer_describes_the_column(
    stored: str, footer: Callable[[pa.Table], pa.Table], tmp_path: Path
) -> None:
    """The column is text and a data column; another index and another dtype stay."""
    path = tmp_path / "t.parquet"
    pq.write_table(footer(pa.Table.from_pandas(STORED_FRAMES[stored])), path)
    lazy = LazySource(path, read_as_text=("k",))
    for table in (lazy.to_table(), pa.Table.from_batches(lazy.iter_batches(2), lazy.schema)):
        frame = table.to_pandas()
        assert [None if v is None else v for v in frame["k"]] == ["7", "14", None]
        assert str(frame["n"].dtype) == "Int64"
        kept = ["z"] if stored.endswith("of_two") else [None]
        assert list(frame.index.names) == kept


@pytest.mark.parametrize("route", ["default", "full_frame", "chunked"])
@pytest.mark.parametrize("footer", [_same, _legacy])
@pytest.mark.parametrize("stored", ["column", "number_index", "text_index"])
def test_a_job_reads_the_column_from_each_footer(
    stored: str, footer: Callable[[pa.Table], pa.Table], route: str, tmp_path: Path
) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(footer(pa.Table.from_pandas(STORED_FRAMES[stored])), path)
    source = {"type": "file", "format": "parquet", "path": str(path), "read_as_text": ["k"]}
    columns = [{"name": name, "strategy": "passthrough"} for name in ("k", "n", "z")]
    out = run(validated(tmp_path, {"t": source}, {"t": columns}), route).outputs["t"]
    assert out["k"].to_pylist() == ["7", "14", None]
    assert out["n"].to_pylist() == [1, 2, 3]


WIDE = [10**58 + n for n in range(7)]


@pytest.fixture
def wide(tmp_path: Path) -> SubsetSource:
    """IDs of 59 digits, more than a Polars decimal holds, in row groups of three."""
    path = tmp_path / "wide.parquet"
    ids = pa.array([Decimal(v) for v in WIDE], pa.decimal256(60, 0))
    pq.write_table(pa.table({"n": range(7), "k": ids}), path, row_group_size=3)
    return SubsetSource(str(path), "parquet", read_as_text=("k",))


def test_a_subset_reads_an_id_wider_than_its_frame_library(
    wide: SubsetSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_inputs, "_BATCH_ROWS", 2)
    table = _inputs.as_input("t", wide)
    text = [str(v) for v in WIDE]
    assert dict(table.polars_schema) == {"n": pl.Int64, "k": pl.String}
    assert table.num_rows == 7
    keys = table.key_frame(["k", "n"])
    assert keys.columns == [RI, "k", "n"]
    assert keys.schema[RI] == pl.UInt32
    assert keys[RI].to_list() == list(range(7))
    assert keys["k"].to_list() == text
    assert table.key_frame([]).to_dict(as_series=False) == {RI: list(range(7))}
    rows = table.filtered_frame([6, 0, 3])  # type: ignore[attr-defined]
    assert rows.to_dict(as_series=False) == {"n": [0, 3, 6], "k": [text[i] for i in (0, 3, 6)]}
    none = table.filtered_frame([])  # type: ignore[attr-defined]
    assert (none.height, dict(none.schema)) == (0, {"n": pl.Int64, "k": pl.String})


def test_a_subset_opens_the_file_in_its_own_role(
    wide: SubsetSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = fileaccess.current()
    asked: list[tuple[FileRole, str]] = []

    class Recording:
        def open_read(self, request: Any) -> Any:
            asked.append((request.role, request.field_key))
            return policy.open_read(request)

    monkeypatch.setattr(fileaccess, "current", Recording)
    table = _inputs.as_input("t", wide)
    table.key_frame(["k"])
    table.filtered_frame([1])  # type: ignore[attr-defined]
    assert asked == [(FileRole.SUBSET_INPUT, "subset.sources.t.path")] * 2
