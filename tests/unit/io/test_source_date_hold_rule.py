"""AT-V12 to AT-V15: the holdable-cell rule (rule 5) at the function.

Expectations are literals written from the rule: a plain date or timestamp cell is holdable when
its day is in calendar years 1 to 9999, a nanosecond cell is not the int64 minimum, and a zoned
cell also keeps its local time in years 1 to 9999. Nothing here runs a route.
"""

from __future__ import annotations

import json
import random
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.io import SourceDateUnrepresentableError, check_source_dates, source_dates

INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1
DAY_MS = 86_400_000
FIRST_DAY, LAST_DAY = -719_162, 2_932_896  # 0001-01-01 and 9999-12-31 as days since 1970
TEXT = f"[{reasons.runtime.SOURCE_DATE_UNREPRESENTABLE}]"

# First and last tick of years 1 to 9999 in UTC, per unit (the int64 range caps `ns`).
SPAN = {
    "s": (-62_135_596_800, 253_402_300_799),
    "ms": (-62_135_596_800_000, 253_402_300_799_999),
    "us": (-62_135_596_800_000_000, 253_402_300_799_999_999),
    "ns": (INT64_MIN + 1, INT64_MAX),
}


def _admits(table: pa.Table, read: tuple[str, ...] = ()) -> bool:
    return check_source_dates(table, table="t", date_read=read) is table


def _refusal(table: pa.Table, read: tuple[str, ...] = ()) -> SourceDateUnrepresentableError:
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        check_source_dates(table, table="t", date_read=read)
    return caught.value


def _col(values: list[int | None], arrow_type: pa.DataType) -> pa.Table:
    return pa.table({"c": pa.array(values, pa.int64()).cast(arrow_type)})


# ---- AT-V12: every unit and edge --------------------------------------------------------------


@pytest.mark.parametrize("unit", SPAN)
def test_naive_timestamp_edges(unit: str) -> None:
    low, high = SPAN[unit]
    arrow_type = pa.timestamp(unit)
    assert _admits(_col([low, high, None], arrow_type))
    if unit != "ns":
        assert _refusal(_col([low - 1], arrow_type)).count == 1
        assert _refusal(_col([high + 1], arrow_type)).count == 1


def test_nanosecond_int64_extremes() -> None:
    arrow_type = pa.timestamp("ns")
    assert _refusal(_col([INT64_MIN], arrow_type)).count == 1  # pandas reads it as NaT
    assert _admits(_col([INT64_MIN + 1, INT64_MAX], arrow_type))


@pytest.mark.parametrize(("value", "ok"), [(FIRST_DAY, True), (FIRST_DAY - 1, False)])
def test_date32_low_edge(value: int, ok: bool) -> None:
    table = pa.table({"c": pa.array([value], pa.int32()).cast(pa.date32())})
    assert _admits(table) if ok else _refusal(table).count == 1


@pytest.mark.parametrize(("value", "ok"), [(LAST_DAY, True), (LAST_DAY + 1, False)])
def test_date32_high_edge(value: int, ok: bool) -> None:
    table = pa.table({"c": pa.array([value], pa.int32()).cast(pa.date32())})
    assert _admits(table) if ok else _refusal(table).count == 1


def test_date32_extremes_refused() -> None:
    table = pa.table({"c": pa.array([-(2**31), 2**31 - 1, 0], pa.int32()).cast(pa.date32())})
    assert _refusal(table).count == 2


def test_date64_uses_the_truncated_day() -> None:
    # -62135596800001 ms is day -719162.0000000116: truncated, it is still 0001-01-01.
    first = FIRST_DAY * DAY_MS
    assert _admits(_col([first - 1], pa.date64()))
    assert _refusal(_col([first - DAY_MS], pa.date64())).count == 1
    assert _admits(_col([(LAST_DAY + 1) * DAY_MS - 1], pa.date64()))
    assert _refusal(_col([(LAST_DAY + 1) * DAY_MS], pa.date64())).count == 1


def _arrow_date64_descriptor(table: pa.Table) -> pa.Table:
    entry = {
        "name": "c",
        "field_name": "c",
        "pandas_type": "date",
        "numpy_type": "date64[pyarrow]",
        "metadata": None,
    }
    blob = {"index_columns": [], "column_indexes": [], "columns": [entry]}
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def test_date64_arrow_dtype_descriptor_floors_the_day() -> None:
    table = _col([FIRST_DAY * DAY_MS - 1], pa.date64())
    assert _admits(table)  # no descriptor: main's truncated day, still year 1
    flooring = _arrow_date64_descriptor(table)
    assert _refusal(flooring).count == 1  # scalar access floors it to the day before year 1
    assert _admits(_arrow_date64_descriptor(_col([FIRST_DAY * DAY_MS], pa.date64())))


def test_a_read_date64_judges_the_day_too() -> None:
    table = _col([(LAST_DAY + 1) * DAY_MS], pa.date64())
    assert _refusal(table, ("c",)).count == 1


# ---- zones: literal rows ----------------------------------------------------------------------


def _zoned(value: int, unit: str, zone: str) -> pa.Table:
    return _col([value], pa.timestamp(unit, zone))


@pytest.mark.parametrize(
    ("unit", "zone", "offset_s", "edge"),
    [
        ("us", "Asia/Kolkata", 19_800, "high"),
        ("us", "-06:00", -21_600, "low"),
        ("us", "Pacific/Kiritimati", 50_400, "high"),
        ("ms", "+05:30", 19_800, "high"),
        ("s", "-08:00", -28_800, "low"),
    ],
)
def test_local_time_must_stay_in_the_calendar(
    unit: str, zone: str, offset_s: int, edge: str
) -> None:
    ticks = {"s": 1, "ms": 1_000, "us": 1_000_000}[unit]
    low, high = SPAN[unit]
    shift = offset_s * ticks
    if edge == "high":  # an east zone pushes the last UTC instants into year 10000
        assert _admits(_zoned(high - shift, unit, zone))
        assert _refusal(_zoned(high - shift + ticks, unit, zone)).count == 1
    else:  # a west zone pushes the first UTC instants before year 1
        assert _admits(_zoned(low - shift, unit, zone))
        assert _refusal(_zoned(low - shift - ticks, unit, zone)).count == 1


def test_new_york_local_mean_time_at_the_low_edge() -> None:
    # pytz rounds the zone's first offset to -4:56, so year 1 starts 17,760 s into the UTC day.
    low, _ = SPAN["s"]
    assert _admits(_zoned(low + 17_760, "s", "America/New_York"))
    assert _refusal(_zoned(low + 17_759, "s", "America/New_York")).count == 1


@pytest.mark.parametrize("zone", ["Australia/Sydney", "Pacific/Auckland", "Europe/Berlin"])
def test_the_resolver_offset_at_the_nanosecond_edge(zone: str) -> None:
    # pytz keeps the last rule after 2037, so these zones lie east of UTC at 2262-04-11.
    _, high = SPAN["ns"]
    assert _refusal(_zoned(high - 1_000_000_000, "ns", zone)).count == 1


def test_a_zone_that_does_not_resolve_refuses_by_non_null_count() -> None:
    table = _col([0, None, 5], pa.timestamp("us", "Nope/Zone"))
    assert _refusal(table).count == 2
    empty = _col([], pa.timestamp("us", "Nope/Zone"))
    assert _refusal(empty).count == 0
    assert _refusal(_col([None, None], pa.timestamp("us", "Nope/Zone"))).count == 0


@pytest.mark.parametrize("zone", ["+0530", "-0800", "dateutil/Nope", "tzlocal()"])
def test_a_zone_string_pyarrow_refuses_refuses_by_non_null_count(zone: str) -> None:
    # pandas alone resolves `+0530` (as +05:00), `-0800` and `tzlocal()`, and raises TypeError for
    # `dateutil/Nope`. pyarrow refuses all four, so the column could not be converted later.
    error = _refusal(_col([0, None, 5], pa.timestamp("us", zone)))
    assert error.count == 2
    assert zone not in str(error)


@pytest.mark.parametrize("zone", ["Europe/London", "+05:30", "UTC"])
def test_a_zone_string_pyarrow_accepts_is_admitted(zone: str) -> None:
    assert _admits(_col([0, None, 5], pa.timestamp("us", zone)))


def test_a_resolving_zone_admits_an_empty_and_an_all_null_column() -> None:
    assert _admits(_col([], pa.timestamp("us", "America/New_York")))
    assert _admits(_col([None], pa.timestamp("us", "America/New_York")))


# ---- AT-V13: band draws against real conversion ----------------------------------------------

ZONES = [
    "America/New_York",
    "Asia/Kolkata",
    "Australia/Sydney",
    "Pacific/Auckland",
    "Europe/London",
]


def _converts(value: int, unit: str, zone: str) -> bool:
    series = pd.Series(pa.array([value], pa.int64()).cast(pa.timestamp(unit, zone)).to_pandas())
    try:
        return 1 <= series.iloc[0].year <= 9999
    except (OverflowError, ValueError, OutOfBounds):
        return False


OutOfBounds = pd.errors.OutOfBoundsDatetime


@pytest.mark.parametrize("unit", ["ns", "us"])
@pytest.mark.parametrize("zone", ZONES)
def test_band_values_agree_with_the_real_conversion(unit: str, zone: str) -> None:
    low, high = SPAN[unit]
    ticks = {"us": 1_000_000, "ns": 1_000_000_000}[unit]
    rng = random.Random(f"{unit}{zone}")
    for edge, sign in ((low, 1), (high, -1)):
        for _ in range(40):
            value = edge + sign * rng.randrange(0, 2 * 86_400 * ticks)
            try:
                got = _admits(_zoned(value, unit, zone))
            except SourceDateUnrepresentableError:
                got = False
            try:
                want = _converts(value, unit, zone)
            except pd.errors.OutOfBoundsDatetime:
                want = False
            assert got == want


# ---- AT-V14: layouts --------------------------------------------------------------------------


def _chunked(values: list[int | None], arrow_type: pa.DataType, sizes: list[int]) -> pa.Table:
    arrays, start = [], 0
    for size in sizes:
        arrays.append(pa.array(values[start : start + size], pa.int64()).cast(arrow_type))
        start += size
    return pa.table({"c": pa.chunked_array(arrays, arrow_type)})


def test_every_layout_gives_the_same_count() -> None:
    bad = SPAN["us"][1] + 1
    values: list[int | None] = [0, bad, None, 5, bad, bad, 7]
    arrow_type = pa.timestamp("us")
    one = _col(values, arrow_type)
    split = _chunked(values, arrow_type, [2, 0, 3, 2])
    batch = one.to_batches()[0]
    for data in (one, split):
        assert _refusal(data).count == 3
    with pytest.raises(SourceDateUnrepresentableError) as caught:
        check_source_dates(batch, table="t", date_read=())
    assert caught.value.count == 3


def test_a_slice_ignores_the_hidden_storage_outside_it() -> None:
    bad = SPAN["us"][1] + 1
    table = _col([bad, 1, 2, bad], pa.timestamp("us")).slice(1, 2)
    assert _admits(table)
    assert _refusal(_col([bad, 1, 2, bad], pa.timestamp("us")).slice(2, 2)).count == 1


def test_a_count_spans_more_than_one_window() -> None:
    bad = SPAN["us"][1] + 1
    values = [bad if i % 1000 == 0 else 0 for i in range(140_000)]
    assert _refusal(_col(values, pa.timestamp("us"))).count == 140


def test_the_first_bad_column_in_schema_order_is_named() -> None:
    bad = pa.array([FIRST_DAY - 1], pa.int32()).cast(pa.date32())
    table = pa.table({"a": bad, "b": bad})
    assert _refusal(table).column == "a"


def test_a_dictionary_column_is_not_judged_by_the_cell_rule() -> None:
    far = pa.array([2**31 - 1, 0], pa.int32()).cast(pa.date32())
    table = pa.table({"c": pa.DictionaryArray.from_arrays(pa.array([1, 1], pa.int8()), far)})
    assert _admits(table)


# ---- the text ---------------------------------------------------------------------------------


def test_the_message_names_the_table_and_column_and_no_value() -> None:
    err = _refusal(pa.table({"c": pa.array([2**31 - 1], pa.int32()).cast(pa.date32())}))
    text = str(err)
    assert text.startswith(TEXT)
    assert "'t'" in text and "'c'" in text
    assert "5881580" not in text and "2147483647" not in text and "5881" not in text
    assert err.__cause__ is None and err.__context__ is None


# ---- AT-V15: purity and scratch ---------------------------------------------------------------


@pytest.mark.parametrize("arrow_type", [pa.date32(), pa.date64()])
def test_an_admitted_table_comes_back_as_the_same_object(arrow_type: pa.DataType) -> None:
    storage = pa.int32() if pa.types.is_date32(arrow_type) else pa.int64()
    table = pa.table(
        {"c": pa.array([0, DAY_MS if storage == pa.int64() else 1, None], storage).cast(arrow_type)}
    )
    assert check_source_dates(table, table="t", date_read=("c",)) is table


class _Sizes:
    """Wraps `pyarrow.compute` and records the longest array handed to any kernel."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.longest = 0

    def __getattr__(self, name: str) -> Any:
        func = getattr(self.real, name)

        def wrapped(*args: Any, **kwargs: Any) -> Any:
            for arg in args:
                if isinstance(arg, (pa.Array, pa.ChunkedArray)):
                    self.longest = max(self.longest, len(arg))
            return func(*args, **kwargs)

        return wrapped


@pytest.mark.parametrize("arrow_type", [pa.date32(), pa.date64(), pa.timestamp("us", "UTC")])
def test_no_kernel_sees_more_than_one_window_of_a_ten_million_row_column(
    arrow_type: pa.DataType, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = np.int32 if pa.types.is_date32(arrow_type) else np.int64
    column = pa.array(np.zeros(10_000_000, dtype=storage)).cast(arrow_type)
    sizes = _Sizes(source_dates._pc)
    monkeypatch.setattr(source_dates, "_pc", sizes)
    table = pa.table({"c": column})
    assert check_source_dates(table, table="t", date_read=()) is table
    assert 0 < sizes.longest <= 65_536
