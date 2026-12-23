"""AT-M3 (unit part): `arrow_to_frame` hands pyarrow only the descriptors of the fields it holds.

The projection filter lives in `internal.arrow_meta_prep._projected_meta`. A descriptor of a field
the table no longer carries must not break or change the read of the fields it does carry.
"""

from __future__ import annotations

import datetime
import json
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.internal.arrow_meta_prep import _projected_meta
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.io import SourceDateTypeUnsupportedError, check_source_schema


def _blob(table: pa.Table) -> dict[str, Any]:
    return json.loads(table.schema.metadata[b"pandas"])  # type: ignore[no-any-return]


def _with_blob(table: pa.Table, blob: dict[str, Any]) -> pa.Table:
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def _convert(table: pa.Table) -> pd.DataFrame:
    return arrow_to_frame(table, on_unrepresentable=source_column_unrepresentable("t"))


def _two_column(break_x: str) -> pa.Table:
    frame = pd.DataFrame(
        {
            "c": pd.to_datetime(["2020-01-01", "2020-01-02"]),
            "x": pd.to_datetime(["2021-01-01", "2021-01-02"]),
        }
    )
    table = pa.Table.from_pandas(frame, preserve_index=False)
    blob = _blob(table)
    x = next(e for e in blob["columns"] if e["field_name"] == "x")
    if break_x == "missing_numpy_type":
        del x["numpy_type"]
    else:  # a zone descriptor on a naive timestamp
        x.update(pandas_type="datetimetz")
        x["metadata"] = {"timezone": "America/New_York"}
    return _with_blob(table, blob)


@pytest.mark.parametrize("break_x", ["missing_numpy_type", "zone_mismatch"])
def test_a_projected_away_descriptor_does_not_break_the_read(break_x: str) -> None:
    projected = _two_column(break_x).select(["c"])
    frame = _convert(projected)
    expected = pa.table({"c": projected["c"]}).to_pandas()
    pd.testing.assert_frame_equal(frame, expected)


def test_the_dropped_descriptor_was_a_real_failure_on_the_unfiltered_read() -> None:
    projected = _two_column("missing_numpy_type").select(["c"])
    with pytest.raises(KeyError):
        projected.to_pandas()


def test_nothing_dropped_returns_the_same_table() -> None:
    table = pa.Table.from_pandas(pd.DataFrame({"a": [1], "b": ["x"]}), preserve_index=False)
    assert _projected_meta(table) is table


def test_a_table_without_explicit_field_names_is_left_alone() -> None:
    table = pa.Table.from_pandas(pd.DataFrame({"a": [1], "b": [2]}), preserve_index=False)
    blob = _blob(table)
    del blob["columns"][0]["field_name"]
    legacy = _with_blob(table, blob).select(["b"])
    assert _projected_meta(legacy) is legacy


def test_a_reduced_blob_that_would_not_validate_keeps_the_original() -> None:
    table = _two_column("zone_mismatch")
    blob = _blob(table)
    c = next(e for e in blob["columns"] if e["field_name"] == "c")
    del c["pandas_type"]  # the kept entry is itself malformed
    broken = _with_blob(table, blob).select(["c"])
    assert _projected_meta(broken) is broken


def _frames() -> dict[str, pd.DataFrame]:
    base = pd.DataFrame({"a": [1, 2, 3], "b": [1.0, 2.0, 3.0], "c": ["x", "y", "z"]})
    return {
        "range": base,
        "named_index": base.set_index("c"),
        "multi_index": base.set_index(["a", "c"]),
        # A range that is not the default one is only in the blob, as a range object.
        "custom_range": base.set_axis(pd.RangeIndex(5, 11, 2, name="r")),
    }


_PROJECTIONS = [[], ["a"], ["b"], ["a", "b"], ["b", "c"], ["a", "b", "c"]]


@pytest.mark.parametrize("projection", _PROJECTIONS, ids=lambda p: "+".join(p) or "none")
@pytest.mark.parametrize("kind", ["range", "named_index", "multi_index", "custom_range"])
def test_the_filtered_read_equals_mains_read_where_main_reads(
    kind: str, projection: list[str]
) -> None:
    table = pa.Table.from_pandas(_frames()[kind])
    kept = [n for n in projection if n in table.schema.names]
    projected = table.select(kept)
    try:
        expected = projected.to_pandas()
    except Exception:
        _convert(projected)
        return
    pd.testing.assert_frame_equal(_convert(projected), expected)


def test_a_date_read_field_with_a_mismatched_descriptor_refuses_at_the_schema() -> None:
    table = _two_column("zone_mismatch")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_source_schema(table.schema, table="t", date_read={"x"})
    assert (caught.value.column, caught.value.kind) == ("x", "pandas_metadata")
    check_source_schema(table.schema, table="t", date_read={"c"})


def test_the_full_schema_with_a_missing_key_refuses_a_date_read() -> None:
    table = _two_column("missing_numpy_type")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_source_schema(table.schema, table="t", date_read={"c"})
    assert (caught.value.column, caught.value.kind) == (None, "pandas_metadata")


def test_a_zero_column_projection_keeps_its_rows() -> None:
    table = pa.Table.from_pandas(_frames()["range"])
    frame = _convert(table.select([]))
    assert frame.shape == (3, 0)
    assert table.select([]).to_pandas().shape == (3, 0)


@pytest.mark.parametrize("field_name", ["", None])
def test_an_empty_field_name_keeps_the_name_fallback_zone_restore(field_name: str | None) -> None:
    column = pa.array([1_000_000], pa.int64()).cast(pa.timestamp("us", "UTC"))
    entry = {
        "name": "c",
        "field_name": field_name,
        "pandas_type": "datetimetz",
        "numpy_type": "datetime64[ns]",
        "metadata": {"timezone": "America/New_York"},
    }
    blob = {"index_columns": [], "column_indexes": [], "columns": [entry]}
    table = _with_blob(pa.table({"c": column}), blob)
    expected = table.to_pandas()
    assert str(expected["c"].dt.tz) == "America/New_York"
    pd.testing.assert_frame_equal(_convert(table), expected)
    assert _projected_meta(table) is table


# ---- present_fields_meta, the schema-level reduction behind the admission verdict -----------


def _three_column(break_x: str) -> pa.Table:
    """`id`, a `date32` column `c` and a UTC timestamp `x` whose descriptor is broken."""
    frame = pd.DataFrame(
        {
            "id": [1, 2],
            "c": [datetime.date(2020, 1, 1), datetime.date(2020, 1, 2)],
            "x": pd.to_datetime(["2021-01-01", "2021-01-02"], utc=True),
        }
    )
    table = pa.Table.from_pandas(frame, preserve_index=False)
    blob = _blob(table)
    x = next(e for e in blob["columns"] if e["field_name"] == "x")
    if break_x == "missing_numpy_type":
        del x["numpy_type"]
    else:
        x["metadata"] = {"timezone": "America/New_York"}
    return _with_blob(table, blob)


def test_present_fields_meta_returns_the_same_schema_when_nothing_is_dropped() -> None:
    from decoy_engine._pandas_meta import present_fields_meta

    schema = _two_column("zone_mismatch").schema
    assert present_fields_meta(schema) is schema
    plain = pa.schema([("a", pa.int64())])
    assert present_fields_meta(plain) is plain


def test_present_fields_meta_replaces_only_the_pandas_blob() -> None:
    from decoy_engine._pandas_meta import present_fields_meta

    table = _two_column("missing_numpy_type")
    schema = table.schema.with_metadata({**table.schema.metadata, b"keep": b"1"}).remove(1)
    reduced = present_fields_meta(schema)
    assert reduced is not schema
    assert reduced.names == ["c"] and reduced.types == schema.types
    assert reduced.metadata[b"keep"] == b"1"
    assert [e["field_name"] for e in json.loads(reduced.metadata[b"pandas"])["columns"]] == ["c"]


def test_a_projected_schema_admits_and_the_full_schema_refuses() -> None:
    for break_x in ("missing_numpy_type", "zone_mismatch"):
        table = _three_column(break_x)
        check_source_schema(table.select(["id", "c"]).schema, table="t", date_read={"c"})
        with pytest.raises(SourceDateTypeUnsupportedError) as caught:
            check_source_schema(table.schema, table="t", date_read={"c"} | {"x"})
        assert caught.value.kind == "pandas_metadata"


def test_a_malformed_dropped_sibling_does_not_refuse_a_read_of_a_kept_field() -> None:
    table = _three_column("missing_numpy_type")
    check_source_schema(table.select(["id", "c"]).schema, table="t", date_read={"c"})
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_source_schema(table.schema, table="t", date_read={"c"})
    assert (caught.value.column, caught.value.kind) == (None, "pandas_metadata")


def _run_config(*date_columns: str) -> dict[str, Any]:
    from tests.native._chunked_entry_support import make_config

    columns: list[dict[str, Any]] = [{"name": "id", "strategy": "passthrough"}]
    columns += [
        {
            "name": n,
            "strategy": "date_shift",
            "namespace": "ns",
            "provider_config": {"min_days": -3, "max_days": 3},
        }
        for n in date_columns
    ]
    config = make_config(columns)
    del config["sources"]  # the table is resident
    return config


def _run(config: dict[str, Any], table: pa.Table) -> Any:
    from decoy_engine.execution import run_pipeline
    from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider

    return run_pipeline(
        config,
        {"t": table},
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
        tuning=RunTuning(byte_estimate_routing=False, probe_routing=False),
    )


def test_a_projected_resident_source_passes_the_gate_and_runs() -> None:
    table = _three_column("zone_mismatch").select(["id", "c"])
    assert _run(_run_config("c"), table).outputs["t"].num_rows == 2


def test_the_same_job_over_the_full_table_refuses_a_date_read_of_the_broken_field() -> None:
    table = _three_column("zone_mismatch")
    config = _run_config("c", "x")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _run(config, table)
    assert (caught.value.column, caught.value.kind) == ("x", "pandas_metadata")
