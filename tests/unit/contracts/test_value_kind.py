"""The value-kind table: Arrow types and pandas values agree on one kind per value."""

from __future__ import annotations

import datetime
import decimal
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.contracts.value_kind import family, kind_of_arrow_type, kind_of_values

_D = datetime.date(2020, 1, 15)
_NOW = datetime.datetime(2020, 1, 15, 12, 0, 0)
# (arrow type, one value, expected kind), written out by hand and not derived from the code.
_ZOO: list[tuple[pa.DataType, Any, str]] = [
    (pa.int8(), 1, "integer"),
    (pa.int16(), 1, "integer"),
    (pa.int32(), 1, "integer"),
    (pa.int64(), 1, "integer"),
    (pa.uint8(), 1, "integer"),
    (pa.uint16(), 1, "integer"),
    (pa.uint32(), 1, "integer"),
    (pa.uint64(), 1, "integer"),
    (pa.float16(), 1.5, "float"),
    (pa.float32(), 1.5, "float"),
    (pa.float64(), 1.5, "float"),
    (pa.decimal128(10, 2), decimal.Decimal("1.50"), "decimal"),
    (pa.decimal256(40, 2), decimal.Decimal("1.50"), "decimal"),
    (pa.bool_(), True, "bool"),
    (pa.string(), "a", "string"),
    (pa.large_string(), "a", "string"),
    (pa.date32(), _D, "temporal"),
    (pa.date64(), _D, "temporal"),
    (pa.time32("s"), datetime.time(1, 2, 3), "temporal"),
    (pa.time64("us"), datetime.time(1, 2, 3), "temporal"),
    (pa.timestamp("us"), _NOW, "temporal"),
    (pa.timestamp("us", tz="UTC"), _NOW.replace(tzinfo=datetime.timezone.utc), "temporal"),
    (pa.duration("us"), datetime.timedelta(seconds=3), "temporal"),
    (pa.binary(), b"a", "binary"),
    (pa.large_binary(), b"a", "binary"),
    (pa.binary(1), b"a", "binary"),
    (pa.null(), None, "null"),
    (pa.list_(pa.int64()), [1], "unknown"),
    (pa.struct([("a", pa.int64())]), {"a": 1}, "unknown"),
]


@pytest.mark.parametrize("arrow_type,value,expected", _ZOO, ids=[str(z[0]) for z in _ZOO])
def test_arrow_type_and_converted_values_share_one_kind(
    arrow_type: pa.DataType, value: Any, expected: str
) -> None:
    assert kind_of_arrow_type(arrow_type) == expected
    series = pa.array([value, value], type=arrow_type).to_pandas()
    series = pd.Series(series)
    if expected == "null":
        assert kind_of_values(series) == frozenset()
    else:
        assert kind_of_values(series) == frozenset({expected})


@pytest.mark.parametrize("arrow_type,value,expected", _ZOO[:-3], ids=[str(z[0]) for z in _ZOO[:-3]])
def test_typed_all_null_values_contribute_no_kind(
    arrow_type: pa.DataType, value: Any, expected: str
) -> None:
    series = pd.Series(pa.array([None, None], type=arrow_type).to_pandas())
    assert kind_of_values(series) == frozenset()


def test_bool_is_not_a_number_even_inside_an_object_column() -> None:
    assert kind_of_values(pd.Series([True, 1], dtype=object)) == {"bool", "integer"}
    assert kind_of_values(pd.Series([1, 2.5], dtype=object)) == {"integer", "float"}
    assert kind_of_values(pd.Series(["a", 1], dtype=object)) == {"string", "integer"}


def test_nulls_are_skipped_in_every_representation() -> None:
    assert kind_of_values(pd.Series(["a", None, float("nan")], dtype=object)) == {"string"}
    assert kind_of_values(pd.Series([1, None], dtype="Int64")) == {"integer"}
    assert kind_of_values(pd.Series(["a", None], dtype="string")) == {"string"}
    assert kind_of_values(pd.Series(["a", "b"], dtype="category")) == {"string"}


def test_family_folds_the_number_kinds_only() -> None:
    assert {family(k) for k in ("integer", "float", "decimal")} == {"number"}
    assert family("bool") == "bool" and family("string") == "string"
