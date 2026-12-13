"""One column per `SHARED_SOURCES` entry, with repeated values, for the own-value shortcut tests."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import numpy as np
import pandas as pd
import pyarrow as pa

NAN = float("nan")


def _object(*cells: object) -> pd.Series:
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


def shared_columns() -> dict[str, pd.Series | pa.Array]:
    zone = "Europe/Paris"
    return {
        "arrow-dictionary": pa.DictionaryArray.from_arrays(
            pa.array([0, 1, 0, 2, 1, 0]), pa.array(["1", "1.0", "TX"])
        ),
        "arrow-integer": pa.array([1, 5, 1, -(2**63), 2**63 - 1, 2**63 - 1, 5, 1], pa.int64()),
        "arrow-boolean": pa.array([True, False, True, True, False]),
        "arrow-string": pa.array(["1", "1.0", "1", "TX", "tx", "TX", "0.1"]),
        "arrow-date32": pa.array([dt.date(2020, 1, 1)] * 3 + [dt.date(2021, 2, 3)], pa.date32()),
        "arrow-timestamp": pa.array(
            [pd.Timestamp("2020-01-01 01:00", tz=zone)] * 2 + [pd.Timestamp("2020-01-02", tz=zone)],
            pa.timestamp("ns", tz=zone),
        ),
        "arrow-decimal128": pa.array(
            [Decimal("1.50"), Decimal("1.50"), Decimal("2.00"), Decimal("0.10")],
            pa.decimal128(10, 2),
        ),
        "arrow-float32": pa.array(
            [
                0.0,
                -0.0,
                0.0,
                -0.0,
                0.1,
                0.1,
                NAN,
                NAN,
                1.0,
                np.nextafter(np.float32(1), np.float32(2)),
            ],
            pa.float32(),
        ),
        "arrow-float64": pa.array(
            [0.0, -0.0, 0.0, -0.0, 0.1, 0.1, NAN, NAN, 1.0, np.nextafter(1.0, 2.0), 5.0, 5.0],
            pa.float64(),
        ),
        "pandas-category": pd.Series(pd.Categorical(["1", "TX", "1", "0.1", "TX"])),
        "pandas-numpy-b-i-u-M-f": pd.Series([1, 5, 1, 5, 2**63 - 1, 1]),
        "pandas-datetimetz": pd.Series(
            pd.to_datetime(
                ["2020-01-01 01:00", "2020-01-01 01:00", "2020-01-02 00:00"]
            ).tz_localize(zone)
        ),
        "pandas-arrowdtype": pd.Series([1, 5, 1, 2], dtype=pd.ArrowDtype(pa.int64())),
        "pandas-object-one-exact-type-str-int-bool": _object("1", "TX", "1", "0.1", "TX"),
    }


def unshared_columns() -> dict[str, pd.Series]:
    utc = pd.Timestamp("2020-01-01", tz="UTC")
    return {
        "mixed-zone timestamps": _object(utc, utc.tz_convert("Europe/London")),
        "mixed-scale decimals": _object(Decimal("1.0"), Decimal("1.00"), Decimal("1.0")),
        "mixed int and str": _object(1, "1", 1, "1"),
        "float32 objects": _object(np.float32(0.1), np.float32(0.1)),
        "longdouble": pd.Series(np.array([1, 1], dtype=np.longdouble)),
        "float16": pd.Series(np.array([1, 1], dtype=np.float16)),
        "object dates": _object(dt.date(2020, 1, 1), dt.date(2020, 1, 1)),
        "object bytes": _object(b"a", b"a"),
    }
