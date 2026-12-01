"""Far date or malformed token: pandas alone decides, by the exception type it raises.

A text cell pandas cannot hold is either past its nanosecond bounds (the job refuses it) or not a
date at all (a format error). The classifier asks pandas again with errors raised and reads the
exception type, so no second parser can disagree with it. `strptime` only reads the calendar day
of a far cell so that a declared sentinel can match.
"""

from __future__ import annotations

import datetime
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from pandas.errors import OutOfBoundsDatetime

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.transforms.date_preserve import DateDomain, DateRangeError
from decoy_engine.transforms.dates._days import _parse_text
from tests.parity.date_range._routes import ROUTES, column, config, run_route, source_table
from tests.parity.date_range.test_date_range_sentinel import assert_refused, refusal

DT = "%Y-%m-%d %H:%M:%S"
COMMA = f"{DT},%f"
FAR: list[tuple[str, str]] = [
    (COMMA, "9999-12-31 12:34:56,123456789"),
    (f"{DT}.%f", "9999-12-31 12:34:56.123456789"),
    (f"{DT}.%f", "9999-12-31 12:34:56.1234567"),
    ("%Y-%m-%d %Z", "9999-12-31 EST"),
    ("%Y-%m-%d %Z", "9999-12-31 UTC"),
    ("%Y-%m-%d %z", "9999-12-31 +0100"),
    ("%d/%m/%Y", "31/12/9999"),
    ("%Y%m%d", "99991231"),
    ("%d %b %Y", "31 Dec 9999"),
    ("%Y-%j", "9999-365"),
    ("%G-W%V-%u", "9999-W52-5"),
    ("%Y-%m-%d", "0001-01-01"),
    ("%Y-%m-%d", "2262-04-12"),
    ("%Y-%m-%d", "1677-09-20"),
    ("%Y-%m-%d %H:%M %z", "2262-04-11 23:00 -1000"),
    ("%Y-%m-%d %H:%M %z", "1677-09-21 00:30 +1000"),
]
MALFORMED: list[tuple[str, str]] = [
    ("%Y-%m-%d", "not-a-date"),
    ("%Y-%m-%d", ""),
    ("%Y-%m-%d", "1"),
    ("%Y-%m-%d", "9999-02-30"),
    ("%Y-%m-%d", "9999-13-01"),
    ("%Y-%m-%d", "10000-01-01"),
    ("%Y-%m-%d", "2024-02-30"),
    (COMMA, "9999-12-31 12:34:56.123"),
    ("%Y-%m-%d %Z", "9999-12-31 NOPE"),
    ("%Y-%m-%d %z", "9999-12-31 +2500"),
    (DT, "9999-12-31"),
]


def _pandas_verdict(text: str, fmt: str) -> str:
    try:
        pd.to_datetime(text, format=fmt)
    except OutOfBoundsDatetime:
        return "far"
    except ValueError:
        return "malformed"
    return "date"


def _engine_far(text: str, fmt: str) -> bool:
    # Imported here so the route tests below still collect on a tree without the classifier.
    from decoy_engine.transforms.dates._days import _out_of_bounds

    return _out_of_bounds(text, fmt)


@pytest.mark.parametrize(("fmt", "text"), FAR)
def test_1_a_far_cell_is_out_of_range(fmt: str, text: str) -> None:
    assert _engine_far(text, fmt)


# pandas raises pytz's DST errors (not ValueError) for a wall time that does not exist (spring
# gap) or happens twice (autumn fold) under a named zone. Both are malformed cells.
ZONED = "%Y-%m-%d %H:%M %Z"
DST = [
    (ZONED, "2024-03-10 02:30 America/New_York"),
    (ZONED, "2024-11-03 01:30 America/New_York"),
]


@pytest.mark.parametrize(("fmt", "text"), DST)
def test_1_a_dst_transition_cell_is_malformed_and_raises_nothing(fmt: str, text: str) -> None:
    assert not _engine_far(text, fmt)
    parsed = _parse_text(pd.Series(["2024-03-05 12:00 America/New_York", text]), fmt)
    assert bool(parsed.isna().iloc[1])


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
@pytest.mark.parametrize(("fmt", "text"), DST)
def test_1_a_dst_transition_cell_is_a_format_error_not_an_exception(
    tmp_path: Path, route: str, fmt: str, text: str
) -> None:
    quarantine = tmp_path / "q.jsonl"
    table = source_table(["2024-03-05 12:00 America/New_York", text], pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": fmt},
        quarantine=quarantine,
    )
    if route == "full_frame":
        assert len(column(run_route(route, cfg, table))) == 1
        assert quarantine.exists()
        return
    exc = refusal(route, cfg, table)
    assert isinstance(exc, RowErrorsFailedError)
    for out in (str(exc), repr(exc), repr(exc.__cause__), repr(exc.__context__)):
        assert "New_York" not in out and "2024-03-10" not in out and "2024-11-03" not in out


def test_1_a_time_only_cell_is_in_range() -> None:
    # pandas reads it as 1900-01-01, so it is neither far nor malformed.
    assert _pandas_verdict("12:30 PM", "%I:%M %p") == "date"
    assert not _engine_far("12:30 PM", "%I:%M %p")


@pytest.mark.parametrize(("fmt", "text"), MALFORMED)
def test_1_a_malformed_cell_is_not_out_of_range(fmt: str, text: str) -> None:
    assert _pandas_verdict(text, fmt) in {"malformed", "date"}
    assert not _engine_far(text, fmt)


# 2. The class: a far date under any pandas-parseable format shape is refused, never passed on.
_DATES = st.one_of(
    st.just("0001-01-01"),
    st.builds(
        lambda y, m, d: f"{y:04d}-{m:02d}-{d:02d}",
        st.integers(2263, 9999),
        st.integers(1, 12),
        st.integers(1, 28),
    ),
)
_TIME_TEXT = {"": "", " %H:%M": " 12:34", " %H:%M:%S": " 12:34:56"}
_ZONE_TEXT = {"": "", " %z": " +0100", " %Z": " UTC"}


@settings(
    derandomize=True,
    max_examples=120,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    day=_DATES,
    time=st.sampled_from(list(_TIME_TEXT)),
    separator=st.sampled_from([".", ","]),
    digits=st.integers(1, 9),
    zone=st.sampled_from(list(_ZONE_TEXT)),
)
def test_2_a_far_date_is_never_passed_on_as_malformed(
    day: str, time: str, separator: str, digits: int, zone: str
) -> None:
    fraction = f"{separator}%f" if time == " %H:%M:%S" else ""
    fmt = f"%Y-%m-%d{time}{fraction}{zone}"
    tail = f"{separator}{'123456789'[:digits]}" if fraction else ""

    def text(date: str) -> str:
        return f"{date}{_TIME_TEXT[time]}{tail}{_ZONE_TEXT[zone]}"

    try:  # the same text in year 2000 must parse, so only the year can make it fail
        pd.to_datetime(text("2000-06-15"), format=fmt)
    except ValueError:
        assume(False)
    domain = DateDomain(
        "date_shift",
        None,
        frozenset(),
        fmt,
        datetime.date(1677, 9, 22),
        datetime.date(2262, 4, 10),
        (-30, 30),
    )
    with pytest.raises(DateRangeError):
        domain.partition(pd.Series([text("2000-06-15"), text(day)]))


# 3. The routes: a far cell refuses the job even when format errors are quarantined.
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("fmt", "ordinary", "far"),
    [
        (COMMA, "2024-03-05 01:02:03,123456789", "9999-12-31 12:34:56,123456789"),
        ("%Y-%m-%d %Z", "2024-03-05 EST", "9999-12-31 EST"),
    ],
)
def test_3_a_far_cell_refuses_the_job_with_quarantine_on(
    tmp_path: Path, route: str, fmt: str, ordinary: str, far: str
) -> None:
    quarantine = tmp_path / "q.jsonl"
    table = source_table([ordinary, far], pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": fmt},
        quarantine=quarantine,
        parent=route == "sequential",
    )
    assert_refused(refusal(route, cfg, table), strategy="date_shift")
    assert not quarantine.exists()


# 4. The other direction: a malformed cell is a row error, whatever it looks like.
def test_4_a_malformed_cell_under_the_comma_format_is_quarantined(tmp_path: Path) -> None:
    quarantine = tmp_path / "q.jsonl"
    good = "2024-03-05 01:02:03,123456"
    table = source_table([good, "9999-12-31 12:34:56.123"], pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": COMMA},
        quarantine=quarantine,
    )
    got = column(run_route("full_frame", cfg, table))
    assert len(got) == 1 and got[0] != good
    assert quarantine.exists()


def test_4_a_malformed_cell_without_quarantine_fails_the_job(tmp_path: Path) -> None:
    table = source_table(["2024-03-05 01:02:03,123456", "9999-12-31 12:34:56.123"], pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": COMMA},
    )
    assert isinstance(refusal("full_frame", cfg, table), RowErrorsFailedError)


# 5. A far cell whose calendar day cannot be read is refused, and no cell text escapes.
@pytest.mark.parametrize("route", ["full_frame", "chunked"])
def test_5_a_far_cell_with_an_unreadable_day_is_refused_value_free(
    tmp_path: Path, route: str
) -> None:
    table = source_table(
        ["2024-03-05 01:02:03.123456", "9999-12-31 12:34:56.123456789"], pa.string()
    )
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": f"{DT}.%f"},
    )
    exc = refusal(route, cfg, table)
    assert_refused(exc, strategy="date_shift")
    for text in (str(exc), repr(exc), repr(exc.__cause__), repr(exc.__context__)):
        assert "9999" not in text and "123456789" not in text


# 6. Two zones in one column. Each zoned cell shifts in the offset it was written with
# (DATE-SHIFT-FORMAT S1), so the batch no longer decides the output.
@pytest.mark.parametrize("route", ROUTES)
def test_6_a_column_with_two_zones_masks_without_crashing(tmp_path: Path, route: str) -> None:
    table = source_table(
        ["2024-03-05 12:00 America/New_York", "2024-03-05 12:00 Europe/Paris"], pa.string()
    )
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": ZONED},
        parent=route == "sequential",
    )
    assert len(column(run_route(route, cfg, table))) == 2


TWO_ZONES = [
    "2024-03-05 12:00 America/New_York",
    "2024-03-25 12:00 Europe/Paris",
    "2024-07-05 12:00 America/New_York",
    "2024-03-05 12:00 UTC",
]


# Each cell shifted +10 days in the offset it was written with (pinned, not read from a route).
TWO_ZONES_OUT = [
    "2024-03-15 12:00 UTC-05:00",
    "2024-04-04 12:00 UTC+01:00",
    "2024-07-15 12:00 UTC-04:00",
    "2024-03-15 12:00 UTC",
]


def _two_zone_run(tmp_path: Path, route: str, cells: list[str | None]) -> list[str | None]:
    table = source_table(cells, pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": 10, "max_days": 10, "date_format": ZONED},
        parent=route == "sequential",
    )
    return column(run_route(route, cfg, table, chunk=1))


@pytest.mark.parametrize("route", ROUTES)
def test_6_b_two_zones_match_the_pinned_rows_on_every_route(tmp_path: Path, route: str) -> None:
    assert _two_zone_run(tmp_path, route, TWO_ZONES) == TWO_ZONES_OUT


@pytest.mark.parametrize("route", ["full_frame", "auto", "sequential"])
def test_6_c_a_junk_cell_is_quarantined_the_same_on_every_row_error_route(
    tmp_path: Path, route: str
) -> None:
    cells = [*TWO_ZONES, "junk"]
    counts = []
    for name in ("full_frame", route):
        quarantine = tmp_path / f"{name}.jsonl"
        table = source_table(cells, pa.string())
        cfg = config(
            tmp_path,
            table,
            strategy="date_shift",
            provider_config={"min_days": -30, "max_days": 30, "date_format": ZONED},
            quarantine=quarantine,
            parent=name == "sequential",
        )
        out = column(run_route(name, cfg, table, chunk=1))
        counts.append((out, len(quarantine.read_text().splitlines())))
    assert counts[0] == counts[1] and counts[0][1] == 1
