"""The typed-column catalogue the parity tests share (one passthrough column per type family).

Moved out of `test_untouched_columns_keep_source_type.py` so the round-trip matrix reads the same
types. Each column holds a null (or NaN for the floats) at row 1.
"""

from __future__ import annotations

import datetime as dt
import decimal
from typing import Any

import pandas as pd
import pyarrow as pa

_D = decimal.Decimal
_NAN = float("nan")


def typed_columns(n: int) -> dict[str, pa.Array]:
    """One passthrough column per type family plan section 4 names. Each holds a null (or NaN
    for the floats) at row 1 so a lossy null path shows."""

    def cells(values: list[Any], t: pa.DataType) -> pa.Array:
        return pa.array([values[i % len(values)] for i in range(n)], t)

    return {
        "c_dec12": cells([_D("1.50"), None, _D("-3.25")], pa.decimal128(12, 2)),
        "c_dec256": cells([_D("1.5000"), None, _D("2.2500")], pa.decimal256(40, 4)),
        "c_i8": cells([1, None, -3], pa.int8()),
        "c_i64_null": cells([2**53 + 1, None, 5], pa.int64()),
        "c_u64": cells([2**64 - 1, None, 7], pa.uint64()),
        "c_f32": cells([1.5, _NAN, None], pa.float32()),
        "c_f64": cells([1.5, _NAN, None], pa.float64()),
        "c_date32": cells([dt.date(2020, 1, 2), None, dt.date(1999, 12, 31)], pa.date32()),
        "c_date64": cells([dt.date(2020, 1, 2), None, dt.date(1999, 12, 31)], pa.date64()),
        "c_ts_ms_utc": cells(
            [dt.datetime(2020, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc), None, None],
            pa.timestamp("ms", tz="UTC"),
        ),
        "c_ts_ns": cells(
            [pd.Timestamp("2020-01-02 03:04:05.123456789"), None, None], pa.timestamp("ns")
        ),
        "c_large_string": cells(["aa", None, "cc"], pa.large_string()),
        "c_binary": cells([b"\x00\x01", None, b"z"], pa.binary()),
        "c_list": cells([[1, 2], None, []], pa.list_(pa.int32())),
        "c_struct": cells([{"a": 1}, None, {"a": None}], pa.struct([("a", pa.int16())])),
    }
