"""`offset_groups`: split a parsed text column by the UTC offset each cell was written with."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from decoy_engine.transforms.dates._days import offset_groups

PLUS1 = dt.timezone(dt.timedelta(hours=1))
MINUS5 = dt.timezone(dt.timedelta(hours=-5))


def test_a_naive_or_fixed_offset_dtype_is_one_group_of_the_same_object() -> None:
    naive = pd.Series(pd.to_datetime(["2024-03-05", None]))
    fixed = pd.Series(pd.to_datetime(["2024-03-05 12:00 +0100", "2024-03-06 12:00 +0100"]))
    for parsed in (naive, fixed):
        groups = offset_groups(parsed)
        assert len(groups) == 1
        positions, part = groups[0]
        assert positions.tolist() == list(range(len(parsed)))
        assert part is parsed


def test_object_and_named_zone_input_groups_by_offset_in_first_seen_order() -> None:
    ny = pd.Timestamp("2024-03-05 12:00", tz="America/New_York")
    paris = pd.Timestamp("2024-03-05 12:00", tz="Europe/Paris")
    ny_summer = pd.Timestamp("2024-07-05 12:00", tz="America/New_York")
    parsed = pd.Series([ny, pd.NaT, paris, None, ny_summer, ny], dtype=object)
    groups = offset_groups(parsed)
    assert [g[0].tolist() for g in groups] == [[0, 5], [2], [4]]
    assert [g[1].iloc[0].utcoffset() for g in groups] == [
        dt.timedelta(hours=-5),
        dt.timedelta(hours=1),
        dt.timedelta(hours=-4),
    ]
    assert all(isinstance(g[1].iloc[0].tzinfo, dt.timezone) for g in groups)
    named = pd.Series(pd.DatetimeIndex([ny, ny_summer]))
    assert [g[0].tolist() for g in offset_groups(named)] == [[0], [1]]


def test_a_naive_cell_in_an_object_input_forms_its_own_naive_group() -> None:
    parsed = pd.Series([pd.Timestamp("2024-03-05 12:00", tz=PLUS1), pd.Timestamp("2024-03-05")])
    parsed = parsed.astype(object)
    groups = offset_groups(parsed)
    assert [g[0].tolist() for g in groups] == [[0], [1]]
    assert groups[1][1].iloc[0].tzinfo is None


def test_a_pandas_1_5_datetime_cell_is_grouped_like_a_timestamp() -> None:
    cells = [
        dt.datetime(2024, 3, 5, 12, tzinfo=PLUS1),
        dt.datetime(2024, 3, 5, 12, tzinfo=MINUS5),
        dt.datetime(2024, 3, 6, 12, tzinfo=PLUS1),
    ]
    parsed = pd.Series(np.array(cells, dtype=object), dtype=object)
    groups = offset_groups(parsed)
    assert [g[0].tolist() for g in groups] == [[0, 2], [1]]
