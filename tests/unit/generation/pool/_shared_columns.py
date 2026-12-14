"""Columns for the own-value shortcut tests: one or more per registry entry, with repeated values,
and columns that must get no exact codes."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

NAN = float("nan")
ZONE = "Europe/Paris"


def _object(*cells: object) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


def exact_fixtures() -> dict[str, list[pd.Series | pa.Array | pa.ChunkedArray]]:
    """Registry entry name to the columns that must get exact codes."""
    one_ulp = np.nextafter(np.float32(1), np.float32(2))
    return {
        "arrow-integer": [
            pa.array([1, 5, 1, -(2**63), 2**63 - 1, 2**63 - 1, 5, 1], pa.int64()),
            pa.chunked_array([[1, 5, 1, 2]], type=pa.int64()),
            pa.array([1, 5, 1, 255], pa.uint8()),
        ],
        "arrow-boolean": [pa.array([True, False, True, True, False])],
        "arrow-string": [
            pa.array(["1", "1.0", "1", "TX", "tx", "TX", "0.1", "acct\0A", "acct\0B"]),
            pa.array(["a", "b", "a"], pa.large_string()),
        ],
        "arrow-date32": [pa.array([dt.date(2020, 1, 1)] * 3 + [dt.date(2021, 2, 3)], pa.date32())],
        "arrow-timestamp": [
            pa.array(
                [pd.Timestamp("2020-01-01 01:00", tz=ZONE)] * 2
                + [pd.Timestamp("2020-01-02", tz=ZONE)],
                pa.timestamp("ns", tz=ZONE),
            )
        ],
        "arrow-decimal128": [
            pa.array(
                [Decimal("1.50"), Decimal("1.50"), Decimal("2.00"), Decimal("0.10")],
                pa.decimal128(10, 2),
            )
        ],
        "arrow-float": [
            pa.array([0.0, -0.0, 0.0, -0.0, 0.1, 0.1, NAN, NAN, 1.0, one_ulp], pa.float32()),
            pa.array(
                [0.0, -0.0, 0.0, -0.0, 0.1, 0.1, NAN, NAN, 1.0, np.nextafter(1.0, 2.0), 5.0],
                pa.float64(),
            ),
        ],
        "pandas-declared": [
            pd.Series([1, 5, 1, 5, 2**63 - 1, 1]),
            pd.Series([True, False, True]),
            pd.Series([0.5, 0.5, -0.0, 0.0]),
            pd.Series(pd.to_datetime(["2020-01-01 01:00", "2020-01-01 01:00", "2020-01-02 00:00"])),
            pd.Series(
                pd.to_datetime(
                    ["2020-01-01 01:00", "2020-01-01 01:00", "2020-01-02 00:00"]
                ).tz_localize(ZONE)
            ),
            pd.Series([1, 5, 1, 2], dtype=np.float32),
        ],
        "pandas-object-text": [
            _object("1", "TX", "1", "0.1", "TX", "acct\0A", "acct\0B"),
            pd.Series(["a", "b", "a"], dtype="string"),
        ],
    }


def dictionary_chunk(entries: list[object]) -> pa.DictionaryArray:
    """One dictionary chunk whose indices are `0..n-1` over `entries` (int8 indices)."""
    return pa.DictionaryArray.from_arrays(
        pa.array(range(len(entries)), type=pa.int8()), pa.array(entries)
    )


def signed_zero_dictionaries() -> pa.ChunkedArray:
    """Two one-row dictionary chunks holding `[0.0]` and `[-0.0]`."""
    return pa.chunked_array([dictionary_chunk([[0.0]]), dictionary_chunk([[-0.0]])])


def wide_dictionaries() -> pa.ChunkedArray:
    """Two chunks of 70 labels each: their union does not fit int8 indices."""
    return pa.chunked_array(
        [
            dictionary_chunk([f"a{i}" for i in range(70)]),
            dictionary_chunk([f"b{i}" for i in range(70)]),
        ]
    )


def no_code_columns() -> dict[str, Any]:
    utc = pd.Timestamp("2020-01-01", tz="UTC")
    view = pa.array(["a", "b", "a"], type=pa.string_view())
    return {
        "string_view arrow": view,
        "string_view chunked": pa.chunked_array([view, view]),
        "string_view pandas": pd.Series(pd.arrays.ArrowExtensionArray(view)),
        "multi-chunk int64": pa.chunked_array([[1, 2], [1, 3]], type=pa.int64()),
        "multi-chunk string": pa.chunked_array([["a", "b"], ["a", "c"]]),
        "flat dictionary": pa.DictionaryArray.from_arrays(
            pa.array([0, 1, 0]), pa.array(["1", "1.0"])
        ),
        "signed-zero dictionaries": signed_zero_dictionaries(),
        "wide dictionaries": wide_dictionaries(),
        "categorical": pd.Series(pd.Categorical(["1", "TX", "1"])),
        "arrow dtype flat": pd.Series([1, 5, 1], dtype=pd.ArrowDtype(pa.int64())),
        "arrow dtype chunked": pd.Series(
            pd.arrays.ArrowExtensionArray(pa.chunked_array([[1, 2], [1, 3]], type=pa.int64()))
        ),
        "nullable Int64": pd.Series([1, 2, 1], dtype="Int64"),
        "decimal256": pa.array([Decimal("1.5"), Decimal("1.5")], pa.decimal256(40, 2)),
        "date64": pa.array([dt.date(2020, 1, 1)] * 2, pa.date64()),
        "duration": pa.array([1, 1], pa.duration("s")),
        "binary": pa.array([b"a", b"a"], pa.binary()),
        "list": pa.array([[1], [1]], pa.list_(pa.int64())),
        "struct": pa.array([{"a": 1}, {"a": 1}], pa.struct([("a", pa.int64())])),
        "mixed-zone timestamps": _object(utc, utc.tz_convert("Europe/London")),
        "mixed-scale decimals": _object(Decimal("1.0"), Decimal("1.00"), Decimal("1.0")),
        "object ints": _object(1, 2, 1),
        "object bools": _object(True, False, True),
        "mixed int and str": _object(1, "1", 1, "1"),
        "float32 objects": _object(np.float32(0.1), np.float32(0.1)),
        "longdouble": pd.Series(np.array([1, 1], dtype=np.longdouble)),
        "float16": pd.Series(np.array([1, 1], dtype=np.float16)),
        "object dates": _object(dt.date(2020, 1, 1), dt.date(2020, 1, 1)),
        "object bytes": _object(b"a", b"a"),
        "a null in text": _object("a", None, "a"),
        "a null in ints": pd.Series([1.0, NAN, 1.0]),
        "arrow null": pa.array([1, None, 1], pa.int64()),
        "arrow float16": pa.array(np.array([1, 1], dtype=np.float16)),
        "arrow time": pa.array([dt.time(1, 2)] * 2, pa.time64("us")),
    }


def shared_columns() -> dict[str, pd.Series | pa.Array | pa.ChunkedArray]:
    """Flat `entry:index` view of `exact_fixtures`."""
    return {
        f"{name}:{i}": column
        for name, columns in exact_fixtures().items()
        for i, column in enumerate(columns)
    }


def unshared_columns() -> dict[str, pd.Series | pa.Array]:
    return no_code_columns()
