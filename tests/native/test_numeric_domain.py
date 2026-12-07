"""A1: the numeric admission for bucketize and top_code (`numeric_source_decline`).

Three gates decide whether the native numeric operator may take a column: the real physical
type, the chunk stream guarantee, and the closed pandas-metadata identity shape. A decline
runs the oracle. These are pure-schema tests; native-vs-oracle parity belongs to the slice
that registers the operators.
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._operator_registry import NUMERIC_BUCKET_SOURCE_TYPES
from decoy_engine.execution.native._chunk_schema import (
    NativeChunkSchemaDriftError,
    validate_chunk_schema,
)
from decoy_engine.execution.native._faker_deterministic_admission import (
    C5cIiAdmissionContext,
    metadata_shape_admits,
)
from decoy_engine.execution.native._real_type_admission import (
    numeric_bucket_decline,
    numeric_source_decline,
)
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode

ADMITTED = [
    pa.int8(),
    pa.int16(),
    pa.int32(),
    pa.int64(),
    pa.uint8(),
    pa.uint16(),
    pa.uint32(),
    pa.float64(),
]
DECLINED = [pa.float32(), pa.uint64(), pa.string(), pa.decimal128(10, 2), pa.bool_()]


def _plain(typ: pa.DataType) -> pa.Schema:
    return pa.schema([pa.field("v", typ), pa.field("p", pa.int64())])


def _ctx(schema: pa.Schema) -> C5cIiAdmissionContext:
    return C5cIiAdmissionContext(source_schema=schema)


def _decline(schema: pa.Schema, admission: C5cIiAdmissionContext | None = None):
    return numeric_source_decline(
        "bucketize", "v", table="t", schema=schema, admission=admission or _ctx(schema)
    )


def _from_pandas(df: pd.DataFrame) -> pa.Schema:
    return pa.Table.from_pandas(df, preserve_index=False).schema


@pytest.mark.parametrize("typ", ADMITTED, ids=str)
def test_numeric_family_admits(typ: pa.DataType) -> None:
    assert typ in NUMERIC_BUCKET_SOURCE_TYPES
    assert _decline(_plain(typ)) is None


@pytest.mark.parametrize("typ", DECLINED, ids=str)
def test_other_types_decline_as_not_numeric(typ: pa.DataType) -> None:
    assert typ not in NUMERIC_BUCKET_SOURCE_TYPES
    decline = _decline(_plain(typ))
    assert decline is not None
    assert decline.record.code is RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC
    assert (decline.record.table, decline.record.column) == ("t", "v")


def test_plain_pandas_metadata_admits() -> None:
    df = pd.DataFrame({"v": [1, 2, 3], "p": [1.5, 2.5, 3.5]})
    schema = _from_pandas(df)
    assert schema.metadata is not None and b"pandas" in schema.metadata
    assert _decline(schema) is None
    f64 = _from_pandas(pd.DataFrame({"v": [1.5, float("nan")], "p": [1, 2]}))
    assert _decline(f64) is None


def _tagged_bool_schema() -> pa.Schema:
    plain = _from_pandas(pd.DataFrame({"v": [1, 2], "p": [1, 2]}))
    blob = plain.metadata[b"pandas"].replace(
        b'"numpy_type": "int64"', b'"numpy_type": "bool[pyarrow]"', 1
    )
    return plain.with_metadata({b"pandas": blob})


def _masked_cases() -> dict[str, pa.Schema]:
    return {
        "Int64": _from_pandas(
            pd.DataFrame({"v": pd.array([1, None, 3], dtype="Int64"), "p": [1, 2, 3]})
        ),
        "Int8": _from_pandas(
            pd.DataFrame({"v": pd.array([1, None, 3], dtype="Int8"), "p": [1, 2, 3]})
        ),
        "Float64": _from_pandas(
            pd.DataFrame({"v": pd.array([1.5, None], dtype="Float64"), "p": [1, 2]})
        ),
        "double[pyarrow]": _from_pandas(
            pd.DataFrame({"v": pd.array([1.5, 2.5], dtype="double[pyarrow]"), "p": [1, 2]})
        ),
        "Float32": _from_pandas(
            pd.DataFrame({"v": pd.array([1.5, 2.5], dtype="Float32"), "p": [1, 2]})
        ),
        "int64[pyarrow]": _from_pandas(
            pd.DataFrame({"v": pd.array([1, 2], dtype="int64[pyarrow]"), "p": [1, 2]})
        ),
        "tagged bool[pyarrow]": _tagged_bool_schema(),
        "malformed blob": _plain(pa.int64()).with_metadata({b"pandas": b"{not json"}),
    }


@pytest.mark.parametrize("case", list(_masked_cases()))
def test_non_identity_pandas_metadata_declines(case: str) -> None:
    schema = _masked_cases()[case]
    decline = _decline(schema)
    assert decline is not None, case
    assert decline.record.code is RouteDeclineCode.FALLBACK_POLICY_NOT_NATIVE
    assert decline.reason == "pandas_metadata_not_identity:v"


def test_masked_integer_has_a_numeric_arrow_type_but_declines() -> None:
    schema = _masked_cases()["Int64"]
    assert schema.field("v").type == pa.int64()
    decline = _decline(schema)
    assert decline is not None and decline.reason == "pandas_metadata_not_identity:v"


def test_metadata_gate_is_the_generalised_faker_predicate() -> None:
    schema = _plain(pa.float64())
    assert not metadata_shape_admits(schema, column="v", ordinal=0)
    assert metadata_shape_admits(
        schema, column="v", ordinal=0, target_types=NUMERIC_BUCKET_SOURCE_TYPES
    )


def test_serialized_code_is_exact() -> None:
    assert RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC.value == "source_type_not_numeric"
    assert reasons.route.SOURCE_TYPE_NOT_NUMERIC == "source_type_not_numeric"
    assert ("route", "source_type_not_numeric") in reasons.REASONS


def test_decline_details_hold_names_only() -> None:
    secret = "ssn-123-45-6789"
    schema = pa.schema([pa.field(secret, pa.string())])
    decline = numeric_source_decline(
        "top_code", secret, table="t", schema=schema, admission=_ctx(schema)
    )
    assert decline is not None
    assert decline.reason == f"top_code_source_type_not_numeric:{secret}:string"
    named = pa.schema([pa.field(secret, pa.int64())])
    bad = numeric_source_decline("bucketize", secret, table="t", schema=named, admission=None)
    assert bad is not None and bad.reason == f"chunk_schema_not_guaranteed:{secret}"


def test_stream_without_producer_guarantee_declines() -> None:
    decline = numeric_source_decline(
        "bucketize", "v", table="t", schema=_plain(pa.int64()), admission=None
    )
    assert decline is not None
    assert decline.record.code is RouteDeclineCode.FALLBACK_POLICY_NOT_NATIVE
    assert decline.reason == "chunk_schema_not_guaranteed:v"
    # The type gate runs first: a non-numeric column reports its own code.
    first = numeric_source_decline(
        "bucketize", "v", table="t", schema=_plain(pa.string()), admission=None
    )
    assert first is not None and first.record.code is RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC


def test_guaranteed_schema_outside_the_closed_shape_declines() -> None:
    chunk_schema = _plain(pa.int64())
    guaranteed = _masked_cases()["Int64"]
    decline = numeric_source_decline(
        "bucketize", "v", table="t", schema=chunk_schema, admission=_ctx(guaranteed)
    )
    assert decline is not None and decline.reason == "pandas_metadata_not_identity:v"


def test_later_chunk_type_drift_is_refused_by_the_existing_check() -> None:
    first = pa.table({"v": pa.array([1], pa.int64())})
    later = pa.table({"v": pa.array([1.5], pa.float64())})
    with pytest.raises(NativeChunkSchemaDriftError):
        validate_chunk_schema(first.schema, later, table="t", chunk_index=1)
    assert all(c.name != "SOURCE_TYPE_DRIFT" for c in RouteDeclineCode)


def test_nullable_float32_declines_as_metadata_not_float32_type() -> None:
    """AT-A1-2: a nullable pandas Float32 has Arrow float32, but the metadata gate speaks first."""
    schema = _masked_cases()["Float32"]
    assert schema.field("v").type == pa.float32()
    decline = _decline(schema)
    assert decline is not None
    assert decline.record.code is RouteDeclineCode.FALLBACK_POLICY_NOT_NATIVE
    assert decline.reason == "pandas_metadata_not_identity:v"
    # AT-A1-1: a plain float32 has no pandas metadata and stays a type decline.
    plain = _decline(_plain(pa.float32()))
    assert plain is not None
    assert plain.record.code is RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC


def _builtin_extension_companions() -> list[pa.DataType]:
    found = [pa.json_(pa.string())]
    if hasattr(pa, "uuid"):
        found.append(pa.uuid())
    return found


@pytest.mark.parametrize("companion", _builtin_extension_companions(), ids=str)
def test_companion_outside_the_allowlist_declines(companion: pa.DataType) -> None:
    """AT-A1-5: a metadata-free schema with an int64 target and a built-in extension companion
    is not admitted; any companion type outside the allowlist declines with its code."""
    schema = pa.schema([pa.field("v", pa.int64()), pa.field("p", companion)])
    decline = _decline(schema)
    assert decline is not None
    assert decline.record.code is RouteDeclineCode.FALLBACK_POLICY_NOT_NATIVE
    assert decline.reason == "pandas_metadata_not_identity:v"
    ts = pa.schema([pa.field("v", pa.int64()), pa.field("p", pa.timestamp("us"))])
    ts_decline = _decline(ts)
    assert ts_decline is not None and ts_decline.reason == "pandas_metadata_not_identity:v"


def test_the_numeric_scan_reaches_a_declined_column_after_an_admitted_one() -> None:
    """AT-A5-6 unit cell: a column that passes cannot end the scan."""
    schema = pa.schema([pa.field("a", pa.int64()), pa.field("b", pa.float32())])
    nodes = [SimpleNamespace(strategy="top_code", column=c) for c in ("a", "b")]
    decline = numeric_bucket_decline(nodes, schema, table="t", admission=_ctx(schema))
    assert decline is not None
    assert (decline.record.column, decline.record.code) == (
        "b",
        RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC,
    )
    assert numeric_bucket_decline(nodes[:1], schema, table="t", admission=_ctx(schema)) is None


def test_the_numeric_scan_ignores_other_strategies() -> None:
    schema = pa.schema([pa.field("s", pa.string())])
    nodes = [SimpleNamespace(strategy="redact", column="s")]
    assert numeric_bucket_decline(nodes, schema, table="t", admission=None) is None
