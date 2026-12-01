"""`bind_date_read`: the one binding of date-read candidates to a schema, for both doors."""

from __future__ import annotations

import json

import pandas as pd
import pyarrow as pa

from decoy_engine.io import bind_date_read


def _indexed() -> pa.Schema:
    frame = pd.DataFrame({"a": [1, 2], "c": pd.to_datetime(["2020-01-01", "2020-01-02"])})
    return pa.Table.from_pandas(frame.set_index("a")).schema


def test_a_candidate_binds_by_exact_name() -> None:
    schema = pa.schema([("c", pa.date32()), ("d", pa.date32())])
    assert bind_date_read(schema, {"c", "missing"}) == frozenset({"c"})
    kelvin = chr(0x212A)
    assert bind_date_read(pa.schema([(kelvin, pa.date32())]), {"K"}) == frozenset()


def test_a_stored_index_field_is_never_a_read() -> None:
    schema = _indexed()
    assert "a" in schema.names
    assert bind_date_read(schema, {"a", "c"}) == frozenset({"c"})


def test_no_candidate_never_parses_the_blob() -> None:
    schema = pa.schema([("c", pa.date32())]).with_metadata({b"pandas": b"{not json"})
    assert bind_date_read(schema, set()) == frozenset()
    assert bind_date_read(schema, {"absent"}) == frozenset()


def test_a_malformed_blob_keeps_the_candidates() -> None:
    schema = pa.schema([("c", pa.date32())]).with_metadata({b"pandas": b"{not json"})
    assert bind_date_read(schema, {"c"}) == frozenset({"c"})


def test_the_index_is_read_from_the_blob_of_the_present_fields() -> None:
    """A dropped sibling with a broken descriptor does not hide the stored index of a field the
    schema still holds."""
    schema = _indexed()
    blob = json.loads(schema.metadata[b"pandas"])
    blob["columns"].append({"name": "gone", "field_name": "gone", "pandas_type": "int64"})
    schema = schema.with_metadata({b"pandas": json.dumps(blob).encode()})
    assert bind_date_read(schema, {"a", "c"}) == frozenset({"c"})
