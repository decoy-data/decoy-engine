"""AT-M1: the pandas descriptor verdict against what pyarrow's `to_pandas` really does.

Expectations are written from the rules of section 4.4b (rule 3), and the conversion itself is the
oracle: an `identity` verdict must leave the field as `ignore_metadata=True` reads it, and a
`meaning_change` or `malformed` verdict must match a conversion that differs or raises.
"""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from decoy_engine._pandas_meta import (
    MalformedMeta,
    SourceMeta,
    column_metadata,
    pairs_for,
    pandas_nullable_columns,
    parse_source_meta,
)
from decoy_engine.io import SourceDateTypeUnsupportedError, check_source_dates
from decoy_engine.io._descriptor_channels import descriptor_verdict

_FIX = (
    "The pandas metadata stored with this table would change this column or cannot be read. "
    "Remove or rewrite the pandas metadata, or cast the column to the zoned timestamp type "
    "the metadata names."
)
_TEXT = ["2020-01-01", "2020-01-02"]


def _ts(unit: str, tz: str | None) -> pa.DataType:
    return pa.timestamp(unit, tz=tz)


def _values(t: pa.DataType) -> pa.Array:
    if pa.types.is_date32(t):
        return pa.array([18262, 18263], pa.int32()).cast(t)
    if pa.types.is_date64(t):
        return pa.array([1_577_836_800_000, 1_577_923_200_000], pa.int64()).cast(t)
    if pa.types.is_timestamp(t):
        return pa.array([1_000_000, 2_000_000], pa.int64()).cast(t)
    if pa.types.is_dictionary(t):
        return pa.array(_TEXT).dictionary_encode().cast(t)
    return pa.array(_TEXT, t)


TYPES = {
    "date32": pa.date32(),
    "date64": pa.date64(),
    **{f"ts_{u}": _ts(u, None) for u in ("s", "ms", "us", "ns")},
    "ts_utc": _ts("us", "UTC"),
    "ts_tokyo": _ts("us", "Asia/Tokyo"),
    "ts_offset": _ts("us", "+05:30"),
    "string": pa.string(),
    "large_string": pa.large_string(),
    "dict_text": pa.dictionary(pa.int8(), pa.string()),
}


def entry(name: str, pandas_type: str, numpy_type: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "field_name": name,
        "pandas_type": pandas_type,
        "numpy_type": numpy_type,
        "metadata": extra.pop("metadata", None),
        **extra,
    }


def writer_entry(name: str, t: pa.DataType) -> dict[str, Any]:
    kind, numpy = pairs_for(t)[0]
    return entry(name, kind, numpy, metadata=column_metadata(t))


def table_of(
    columns: dict[str, pa.Array], entries: list[Any], index: list[Any] | None = None
) -> pa.Table:
    blob = {
        "index_columns": index or [],
        "column_indexes": [],
        "columns": entries,
        "attributes": {},
        "pandas_version": "2.0.0",
    }
    table = pa.table(columns)
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def verdict_of(table: pa.Table, name: str) -> str:
    meta = parse_source_meta(table.schema)
    if isinstance(meta, MalformedMeta):
        return "malformed"
    assert isinstance(meta, SourceMeta)
    return descriptor_verdict(table.schema.field(name), meta)


def _frame(table: pa.Table, **kw: Any) -> pd.DataFrame:
    return table.to_pandas(**kw)


def _differs(table: pa.Table, name: str) -> bool:
    try:
        with_meta = _frame(table)
    except Exception:
        return True
    plain = _frame(table, ignore_metadata=True)
    if name not in with_meta.columns or not isinstance(with_meta[name], pd.Series):
        return True
    got, want = with_meta[name], plain[name]
    return got.dtype != want.dtype or got.tolist() != want.tolist()


def _same_values(table: pa.Table, name: str) -> bool:
    """Identity: same label, a Series, and equal values (equal dtype unless an extension dtype)."""
    with_meta, plain = _frame(table), _frame(table, ignore_metadata=True)
    assert isinstance(with_meta[name], pd.Series)
    got, want = with_meta[name], plain[name]
    if got.dtype == want.dtype:
        pd.testing.assert_series_equal(got, want, check_exact=True, check_names=False)
        return True
    return got.tolist() == want.tolist()


def confirm(table: pa.Table, name: str, verdict: str) -> None:
    """Check `verdict` against the conversion itself and against `check_source_dates`."""
    if verdict == "identity":
        assert _same_values(table, name)
        assert check_source_dates(table, table="t", date_read={name}) is table
        return
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_source_dates(table, table="t", date_read={name})
    exc = caught.value
    assert (exc.table, exc.kind) == ("t", "pandas_metadata")
    assert exc.__cause__ is None
    assert exc.__context__ is None
    if verdict == "malformed":
        with pytest.raises(Exception):
            _frame(table)
    else:
        assert _differs(table, name)


# Descriptors laid over a field: (pandas_type, numpy_type, metadata) replacing the writer's own.
_NY = ("datetimetz", "datetime64[ns]", {"timezone": "America/New_York"})
OVERRIDES: dict[str, Any] = {
    "writer": None,
    "new_york_zone": _NY,
    "int64_nullable": ("integer", "Int64", None),
    "dt_utc_extension": ("datetimetz", "datetime64[ns, UTC]", {"timezone": "UTC"}),
    "plain_int64": ("integer", "int64", None),
    "period": ("object", "period[D]", None),
    "interval": ("object", "interval[int64, right]", None),
    "garbage": ("object", "not-a-dtype", None),
    "string_dtype": ("unicode", "string", None),
    "arrow_date32": ("date", "date32[day][pyarrow]", None),
    "arrow_string": ("unicode", "string[pyarrow]", None),
}
RENAMES = {"name_none": None, "name_int": 5, "name_other": "other"}


def _descriptor(t: pa.DataType, override: str) -> dict[str, Any]:
    base = writer_entry("c", t)
    if (spec := OVERRIDES[override]) is not None:
        base.update(pandas_type=spec[0], numpy_type=spec[1], metadata=spec[2])
    return base


def _mutated(t: pa.DataType, key: str) -> tuple[pa.Table, str]:
    entries: list[dict[str, Any]]
    if key in OVERRIDES:
        entries = [_descriptor(t, key)]
    elif key in RENAMES:
        entries = [{**writer_entry("c", t), "name": RENAMES[key]}]
    elif key.startswith("missing_"):
        entries = [{k: v for k, v in writer_entry("c", t).items() if k != key[8:]}]
    else:  # a second field whose descriptor name equals the read field
        entries = [writer_entry("c", t), {**writer_entry("d", pa.string()), "name": "c"}]
    columns = {"c": _values(t)} | ({"d": pa.array(_TEXT)} if key == "name_collision" else {})
    return table_of(columns, entries), "c"


# Stored labels are not judged: the converter names columns by physical field, never by label.
_KEYS = [*OVERRIDES, "missing_numpy_type", "missing_pandas_type"]


@pytest.mark.parametrize("tname", sorted(TYPES))
@pytest.mark.parametrize("key", [*RENAMES, "name_collision"])
def test_a_stored_label_is_identity_for_every_type(tname: str, key: str) -> None:
    table, name = _mutated(TYPES[tname], key)
    assert verdict_of(table, name) == "identity"
    assert check_source_dates(table, table="t", date_read={name}) is table


@settings(
    max_examples=400,
    derandomize=True,
    database=None,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(st.sampled_from(sorted(TYPES)), st.sampled_from(_KEYS))
def test_the_verdict_matches_pyarrow_on_every_type_and_descriptor(tname: str, key: str) -> None:
    table, name = _mutated(TYPES[tname], key)
    confirm(table, name, verdict_of(table, name))


@pytest.mark.parametrize("tname", sorted(TYPES))
def test_the_writer_descriptor_is_identity_for_every_type(tname: str) -> None:
    table, name = _mutated(TYPES[tname], "writer")
    assert verdict_of(table, name) == "identity"
    confirm(table, name, "identity")


@pytest.mark.parametrize("tname", sorted(TYPES))
def test_every_pair_pyarrow_writes_is_identity(tname: str) -> None:
    t = TYPES[tname]
    for pandas_type, numpy_type in pairs_for(t):
        e = entry("c", pandas_type, numpy_type, metadata=column_metadata(t))
        table = table_of({"c": _values(t)}, [e])
        assert verdict_of(table, "c") == "identity", (tname, pandas_type, numpy_type)


# (type, override, verdict): the rows the rules name outright.
PINNED = [
    ("ts_us", "new_york_zone", "meaning_change"),  # zone channel on a naive timestamp
    ("ts_utc", "new_york_zone", "meaning_change"),
    ("ts_us", "dt_utc_extension", "meaning_change"),
    ("string", "int64_nullable", "meaning_change"),
    ("string", "period", "meaning_change"),
    ("ts_ns", "interval", "meaning_change"),
    ("ts_ns", "int64_nullable", "meaning_change"),
    ("string", "string_dtype", "identity"),
    ("large_string", "string_dtype", "identity"),
    ("dict_text", "string_dtype", "identity"),  # pyarrow skips a StringDtype on a dictionary
    ("ts_ns", "plain_int64", "identity"),  # a plain numpy token asks for nothing
    ("date32", "garbage", "malformed"),
]


@pytest.mark.parametrize(("tname", "override", "verdict"), PINNED)
def test_pinned_rows(tname: str, override: str, verdict: str) -> None:
    table, name = _mutated(TYPES[tname], override)
    assert verdict_of(table, name) == verdict
    confirm(table, name, verdict)


def test_a_timestamp_unit_the_arrow_dtype_does_not_name_is_refused() -> None:
    e = entry("c", "datetime", "timestamp[ms][pyarrow]")
    table = table_of({"c": _values(TYPES["ts_us"])}, [e])
    assert verdict_of(table, "c") == "meaning_change"
    confirm(table, "c", "meaning_change")


def test_arrow_date32_on_date64_is_refused_and_date64_on_date32_is_identity() -> None:
    wrong = table_of({"c": _values(pa.date64())}, [entry("c", "date", "date32[day][pyarrow]")])
    assert verdict_of(wrong, "c") == "meaning_change"
    confirm(wrong, "c", "meaning_change")
    right = table_of({"c": _values(pa.date32())}, [entry("c", "date", "date64[ms][pyarrow]")])
    assert verdict_of(right, "c") == "identity"
    confirm(right, "c", "identity")


def test_a_categorical_descriptor_on_a_timestamp_asks_for_nothing() -> None:
    table = table_of({"c": _values(TYPES["ts_ns"])}, [entry("c", "categorical", "uint64")])
    assert verdict_of(table, "c") == "identity"


@pytest.mark.parametrize(
    "metadata",
    [["America/New_York"], "America/New_York", 1, {"timezone": 5}, {"timezone": ["UTC"]}],
)
def test_wrong_typed_zone_metadata_is_malformed_and_raises_in_pyarrow(metadata: Any) -> None:
    t = _ts("ns", "UTC")
    table = table_of(
        {"c": _values(t)}, [entry("c", "datetimetz", "datetime64[ns]", metadata=metadata)]
    )
    assert verdict_of(table, "c") == "malformed"
    with pytest.raises((AttributeError, TypeError)):
        _frame(table)
    confirm(table, "c", "malformed")


def test_a_datetimetz_entry_without_a_metadata_key_is_malformed() -> None:
    e = writer_entry("c", _ts("ns", "UTC"))
    del e["metadata"]
    table = table_of({"c": _values(_ts("ns", "UTC"))}, [e])
    assert verdict_of(table, "c") == "malformed"
    confirm(table, "c", "malformed")


@pytest.mark.parametrize("missing", ["field_name_null", "field_name_empty", "field_name_absent"])
def test_zone_and_extension_channels_resolve_a_field_name_differently(missing: str) -> None:
    def blob_entry(t: pa.DataType, numpy_type: str, pandas_type: str, md: Any) -> dict[str, Any]:
        e = entry("c", pandas_type, numpy_type, metadata=md)
        if missing == "field_name_absent":
            del e["field_name"]
        else:
            e["field_name"] = None if missing == "field_name_null" else ""
        return e

    zone = table_of(
        {"c": _values(_ts("ns", "UTC"))},
        [
            blob_entry(
                _ts("ns", "UTC"), "datetime64[ns]", "datetimetz", {"timezone": "America/New_York"}
            )
        ],
    )
    # The zone channel falls back to `name`, so it fires whichever way the key is empty.
    assert verdict_of(zone, "c") == "meaning_change"
    confirm(zone, "c", "meaning_change")
    ext = table_of({"c": _values(pa.string())}, [blob_entry(pa.string(), "Int64", "integer", None)])
    expected = "meaning_change" if missing == "field_name_absent" else "identity"
    assert verdict_of(ext, "c") == expected  # a present-but-empty key resolves to no field
    if expected == "meaning_change":
        confirm(ext, "c", expected)


def test_an_index_entry_without_a_field_name_that_is_keyed_like_a_data_field_is_malformed() -> None:
    # The plan's row (section 4.4b, AT-M1 lookup rows) asks for this blob to set `c`'s dtype.
    # pyarrow reads the index string through the entries' keys, and here the entry is keyed `c`,
    # so `__index_level_0__` has no entry and `to_pandas` raises: the blob is malformed.
    index_entry = entry("c", "integer", "Int64")
    del index_entry["field_name"]
    table = table_of(
        {"c": _values(pa.string()), "__index_level_0__": pa.array([0, 1])},
        [writer_entry("c", pa.string()), index_entry],
        index=["__index_level_0__"],
    )
    assert verdict_of(table, "c") == "malformed"
    confirm(table, "c", "malformed")


def test_the_first_extension_entry_that_sets_a_dtype_wins() -> None:
    first = entry("c", "unicode", "string")
    second = entry("c", "integer", "Int64")
    table = table_of({"c": _values(pa.string())}, [first, second])
    assert verdict_of(table, "c") == "identity"  # a last-wins lookup would refuse
    confirm(table, "c", "identity")


def test_pandas_nullable_columns_reads_the_same_blobs_as_main() -> None:
    nullable = entry("n", "integer", "Int64")
    cases = {
        "valid": json.dumps({"columns": [nullable]}),
        "no_index_columns": json.dumps({"columns": [nullable]}),
        "other_entry_odd": json.dumps({"columns": [nullable, {"no_name": 1}]}),
        "bad_entry": json.dumps({"columns": [nullable, {"numpy_type": "Int64"}]}),
        "not_an_object": json.dumps([1, 2]),
        "not_json": "{",
    }
    expected = {
        "valid": {"n"},
        "no_index_columns": {"n"},
        "other_entry_odd": {"n"},  # main filters on numpy_type before it reads `name`
        "bad_entry": set(),
        "not_an_object": set(),
        "not_json": set(),
    }
    for name, raw in cases.items():
        schema = pa.schema([("n", pa.int64())]).with_metadata({b"pandas": raw.encode()})
        assert pandas_nullable_columns(schema) == frozenset(expected[name]), name
