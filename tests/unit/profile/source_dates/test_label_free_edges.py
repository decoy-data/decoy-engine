"""Edge cases of the label-free pandas metadata rewrite in `arrow_to_frame`.

Stored column labels never steer the converted frame: columns are named by physical field. The
rewrite must not cost rows, timezones or a coded error, and the date guard must not judge labels.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.io import check_source_schema
from decoy_engine.profile._readers_resident import ResidentTableSource


def _convert(table: pa.Table) -> pd.DataFrame:
    return arrow_to_frame(table, on_unrepresentable=source_column_unrepresentable("t"))


def _with_blob(table: pa.Table, blob: Any) -> pa.Table:
    raw = blob if isinstance(blob, bytes) else json.dumps(blob).encode()
    return table.replace_schema_metadata({b"pandas": raw})


def test_zero_column_projection_keeps_its_rows() -> None:
    table = pa.Table.from_pandas(pd.DataFrame({"a": [1, 2, 3]}), preserve_index=False)
    assert _convert(table.select([])).shape == (3, 0)


def test_empty_field_name_keeps_the_name_fallback_zone_restore() -> None:
    column = pa.array([1_000_000], pa.int64()).cast(pa.timestamp("us", "UTC"))
    entry = {
        "name": "c",
        "field_name": "",
        "pandas_type": "datetimetz",
        "numpy_type": "datetime64[ns]",
        "metadata": {"timezone": "America/New_York"},
    }
    blob = {"index_columns": [], "column_indexes": [], "columns": [entry]}
    table = _with_blob(pa.table({"c": column}), blob)
    assert str(_convert(table)["c"].dt.tz) == "America/New_York"


def _relabelled_dob() -> pa.Table:
    frame = pd.DataFrame({"dob": pd.to_datetime(["2020-01-01", "2020-01-02"])})
    table = pa.Table.from_pandas(frame, preserve_index=False)
    blob = json.loads(table.schema.metadata[b"pandas"])
    blob["columns"][0]["name"] = "birth"
    return _with_blob(table, blob)


def test_a_stored_label_does_not_refuse_a_date_read_field() -> None:
    table = _relabelled_dob()
    check_source_schema(table.schema, table="t", date_read={"dob"})
    frame = _convert(table)
    assert list(frame.columns) == ["dob"]
    assert frame["dob"].dt.year.tolist() == [2020, 2020]


@pytest.mark.parametrize(
    "blob",
    [
        b"{}",
        b"[]",
        b"not json",
        {"columns": [], "index_columns": "x"},
        {"columns": "x", "index_columns": []},
        {"columns": [{"field_name": "a"}], "index_columns": []},
    ],
)
def test_malformed_pandas_metadata_converts_as_plain_arrow(blob: Any) -> None:
    table = _with_blob(pa.table({"a": [1, 2]}), blob)
    frame = ResidentTableSource(table).to_frame()
    assert list(frame.columns) == ["a"]
    assert frame["a"].tolist() == [1, 2]
