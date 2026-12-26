"""What `date_format_problem` accepts for date_shift and for each bucket_perturb bucket.

The parser is `pandas.to_datetime(format=...)`; the sweep at the end of this module holds the
rule to it over every set of one to four date directives.
"""

from __future__ import annotations

import calendar
import datetime as dt
import itertools
import warnings
from collections.abc import Iterator
from typing import Any

import pandas as pd
import pytest

from decoy_engine.plan import PlanCompileError, run_config_only_checks
from decoy_engine.transforms.dates._format_rule import date_format_problem

_BUCKETS = ("week", "month", "quarter")
_STRATEGIES: tuple[str | None, ...] = (None, *_BUCKETS)


# --- date_shift: the format writes a full date ----------------------------------------------


@pytest.mark.parametrize(
    "fmt",
    [
        "%x",
        "%c",
        "%Y-%j",
        "%y%j",
        "%Y-%m-%d",
        "%d/%m/%y",
        "%d %B %Y",
        "%d-%b-%y",
        "%Y-W%W-%w",
        "%y-%U-%a",
        "%Y %U %A",
        "%G-W%V-%u",
        "%G %V %a",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%d %Z",
        "%Y-%m-%d %I:%M %p",
        "%Y-%m-%d %X",
        "%Y-%m-%d %H %p",
        "%Y-%m-%d %%Y",
        "%x %%x",
    ],
)
def test_date_shift_accepts_a_full_date(fmt: str) -> None:
    assert date_format_problem(fmt, bucket=None) is None


@pytest.mark.parametrize(
    "fmt",
    [
        "%Y-%m",
        "%B %Y",
        "%m/%Y",
        "%b %y",
        "%Y",
        "%y",
        "%m-%d",
        "%d",
        "%j",
        "%a",
        "%Y %d",
        "%Y %a",
    ],
)
def test_date_shift_refuses_less_than_a_full_date(fmt: str) -> None:
    problem = date_format_problem(fmt, bucket=None)
    assert problem is not None and "full date" in problem


# --- bucket_perturb: the format is fine enough for the bucket -------------------------------

_DAY = ["%Y-%m-%d", "%m-%d", "%d", "%j", "%a", "%Y %A", "%x", "%c"]
_MONTH_ONLY = ["%Y-%m", "%B %Y", "%m/%Y", "%m", "%b"]
_YEAR_ONLY = ["%Y", "%y", "%Y %H:%M"]


@pytest.mark.parametrize("bucket", _BUCKETS)
@pytest.mark.parametrize("fmt", _DAY)
def test_a_format_with_a_day_serves_every_bucket(fmt: str, bucket: str) -> None:
    assert date_format_problem(fmt, bucket=bucket) is None


@pytest.mark.parametrize("fmt", _MONTH_ONLY)
def test_a_month_format_serves_a_quarter_bucket_only(fmt: str) -> None:
    assert date_format_problem(fmt, bucket="quarter") is None
    for bucket in ("week", "month"):
        problem = date_format_problem(fmt, bucket=bucket)
        assert problem is not None
        assert f"a {bucket} bucket needs" in problem
        other = "month" if bucket == "week" else "week"
        assert f"a {other} bucket needs" not in problem


@pytest.mark.parametrize("bucket", [*_BUCKETS, "fortnight"])
@pytest.mark.parametrize("fmt", _YEAR_ONLY)
def test_a_year_only_format_serves_no_bucket(fmt: str, bucket: str) -> None:
    problem = date_format_problem(fmt, bucket=bucket)
    assert problem is not None
    assert "writes a day" in problem and "at least a month for a quarter bucket" in problem


@pytest.mark.parametrize("fmt", _MONTH_ONLY)
def test_an_unknown_bucket_leaves_a_month_format_to_the_bucket_check(fmt: str) -> None:
    assert date_format_problem(fmt, bucket="fortnight") is None


# --- week forms the parser refuses ----------------------------------------------------------


@pytest.mark.parametrize("bucket", _STRATEGIES)
@pytest.mark.parametrize(
    "fmt", ["%Y-W%W", "%U %w %a", "%Y %U %u", "%G-%m-%d", "%G-W%V", "%Y-W%V-%u", "%G-%j"]
)
def test_a_week_form_the_parser_refuses_is_refused(fmt: str, bucket: str | None) -> None:
    problem = date_format_problem(fmt, bucket=bucket)
    assert problem is not None and ("%U or %W" in problem or "%G or ISO week %V" in problem)


@pytest.mark.parametrize("bucket", _STRATEGIES)
@pytest.mark.parametrize(
    "fmt",
    [
        "%Y-W%W-%w",
        "%Y-W%U-%a",
        "%G-W%V-%u",
        "%G-W%V-%a",
        "%a %d %b %Y",
    ],
)
def test_a_week_form_the_parser_reads_is_accepted(fmt: str, bucket: str | None) -> None:
    assert date_format_problem(fmt, bucket=bucket) is None


# --- a format states each field once ------------------------------------------------------


@pytest.mark.parametrize("bucket", _STRATEGIES)
@pytest.mark.parametrize(
    ("fmt", "field"),
    [
        ("%Y %Y-%m-%d", "year"),
        ("%Y %y %m %d", "year"),
        ("%Y %x", "year"),
        ("%x %c", "month"),
        ("%Y %G %U %a", "year"),
        ("%Y-%m-%d %B", "month"),
        ("%b %m %d %Y", "month"),
        ("%x %d", "day of the month"),
        ("%Y %j %j", "day of the year"),
        ("%Y %U %V %a", "week"),
        ("%Y %U %W %a", "week"),
        ("%Y %U %a %A", "weekday"),
        ("%c %w", "weekday"),
        ("%Y-%m-%d %H %H", "hour"),
        ("%Y-%m-%d %H %I", "hour"),
        ("%Y-%m-%d %I %p %X", "hour"),
        ("%c %H", "hour"),
        ("%Y-%m-%d %M:%M", "minute"),
        ("%Y-%m-%d %X %S", "second"),
        ("%Y-%m-%d %f %f", "fraction of a second"),
        ("%Y-%m-%d %z %z", "time zone"),
        ("%Y-%m-%d %z %Z", "time zone"),
    ],
)
def test_a_field_stated_twice_is_refused(fmt: str, field: str, bucket: str | None) -> None:
    problem = date_format_problem(fmt, bucket=bucket)
    assert problem is not None and f"states the {field} more than once" in problem


@pytest.mark.parametrize("bucket", _STRATEGIES)
@pytest.mark.parametrize(
    "fmt",
    [
        "%Y %j %m %d",
        "%Y %j %m",
        "%Y %j %d",
        "%x %j",
        "%Y %U %w %m %d",
        "%Y %W %a %m",
        "%G %V %a %m %d",
        "%Y %U %w %j",
    ],
)
def test_two_routes_to_the_day_are_refused(fmt: str, bucket: str | None) -> None:
    problem = date_format_problem(fmt, bucket=bucket)
    assert problem is not None and "by more than one route" in problem


@pytest.mark.parametrize(
    ("fmt", "written", "read"),
    [
        ("%Y %j %m %d", "2024 100 03 05", "2024-04-09"),
        ("%Y %U %w %m %d", "2024 10 1 03 05", "2024-03-11"),
        ("%Y %U %w %j", "2024 10 1 100", "2024-04-09"),
    ],
)
def test_the_parser_ignores_one_route_that_disagrees(fmt: str, written: str, read: str) -> None:
    # Why two routes are refused: the parser takes one and drops the other without an error.
    assert pd.to_datetime(pd.Series([written]), format=fmt)[0].date().isoformat() == read


# --- refusal text ---------------------------------------------------------------------------

_MARK = "MARKER-9137"


@pytest.mark.parametrize(
    ("fmt", "bucket"),
    [
        (f"{_MARK} %Y %W", None),
        (f"{_MARK} %G-%m-%d", None),
        (f"{_MARK} %Y-%m", None),
        (f"{_MARK} %Y", "quarter"),
        (f"{_MARK} %Y-%m", "week"),
        (f"{_MARK} %Y-%m", "month"),
        (f"{_MARK} %Y %x", None),
        (f"{_MARK} %Y %j %m %d", None),
    ],
)
def test_a_problem_text_holds_no_part_of_the_format(fmt: str, bucket: str | None) -> None:
    problem = date_format_problem(fmt, bucket=bucket)
    assert problem is not None and "9137" not in problem


@pytest.mark.parametrize(
    ("strategy", "provider_config"),
    [
        ("date_shift", {"date_format": f"{_MARK} %Y-%m"}),
        ("bucket_perturb", {"bucket": "month", "date_format": f"{_MARK} %Y-%m"}),
    ],
)
def test_a_compile_refusal_holds_no_part_of_the_format(
    strategy: str, provider_config: dict[str, Any]
) -> None:
    column = {
        "name": "d",
        "strategy": strategy,
        "namespace": "ns",
        "provider_config": provider_config,
    }
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks({"version": 2, "tables": [{"name": "t", "columns": [column]}]})
    text = f"{exc.value} {exc.value.message} {exc.value.path}"
    assert "9137" not in text


# --- the rule against the parser ------------------------------------------------------------

_DIRECTIVES = "YyGmbBdjaAwuUWVxc"
# What the parser reads for a locale directive under the C locale.
_EXPANSION = {"x": "mdy", "c": "abdHMSY"}
# No 29 February: a format without a year cannot be read back on that day.
_DATES = [
    dt.date.fromisoformat(text)
    for text in (
        "1970-01-01",
        "1999-01-01",
        "1999-12-31",
        "2000-01-02",
        "2015-12-28",
        "2016-01-03",
        "2016-01-04",
        "2020-12-31",
        "2021-01-01",
        "2021-03-15",
        "2021-06-30",
        "2021-07-01",
        "2024-02-28",
        "2024-03-01",
        "2024-12-30",
        "2025-01-05",
        "2038-11-09",
    )
]


_SAME_FIELD = str.maketrans("ybBWVAwu", "YmmUUaaa")


def _formats() -> Iterator[tuple[str, bool]]:
    """Every set of one to four date directives, and whether it names a field twice."""
    for size in range(1, 5):
        for chosen in itertools.combinations(_DIRECTIVES, size):
            fields = "".join(_EXPANSION.get(d, d) for d in chosen)
            yield " ".join("%" + d for d in chosen), len(set(fields)) != len(fields)


def _read(fmt: str) -> list[dt.date] | None:
    """The parser's reading of the listed dates written with ``fmt``, or None if it refuses."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parsed = pd.to_datetime(pd.Series([d.strftime(fmt) for d in _DATES]), format=fmt)
    except Exception:
        return None
    return [value.date() for value in parsed]


def _bucket_days(day: dt.date, bucket: str) -> list[dt.date]:
    if bucket == "week":
        start, size = day - dt.timedelta(days=day.weekday()), 7
    else:
        first = day.month if bucket == "month" else 3 * ((day.month - 1) // 3) + 1
        months = range(first, first + (1 if bucket == "month" else 3))
        start = dt.date(day.year, first, 1)
        size = sum(calendar.monthrange(day.year, m)[1] for m in months)
    return [start + dt.timedelta(days=i) for i in range(size)]


def test_the_rule_agrees_with_the_parser() -> None:
    formats = list(_formats())
    assert len(formats) == 3213
    assert sum(not twice for _, twice in formats) == 2471
    wrong: dict[str, list[str]] = {}
    for fmt, twice in formats:
        read = _read(fmt)
        verdicts = {bucket: date_format_problem(fmt, bucket=bucket) for bucket in _STRATEGIES}
        fields = "".join(_EXPANSION.get(d, d) for d in fmt.replace("%", "").split())
        fields = fields.replace("G", "Y").translate(_SAME_FIELD)
        if len(set(fields)) != len(fields) and None in verdicts.values():
            wrong.setdefault("repeated field", []).append(fmt)
        refused_week_form = any(
            text in (verdicts[None] or "") for text in ("%U or %W", "%G or ISO week %V")
        )
        if not twice and refused_week_form != (read is None):
            wrong.setdefault("week form", []).append(fmt)
        if read is None:
            continue
        if verdicts[None] is None:
            following = dt.timedelta(days=1)
            if read != _DATES or any(
                d.strftime(fmt) == (d + following).strftime(fmt) for d in _DATES
            ):
                wrong.setdefault("date_shift", []).append(fmt)
        for bucket in _BUCKETS:
            if verdicts[bucket] is None and any(
                len({d.strftime(fmt) for d in _bucket_days(day, bucket)}) < 2 for day in _DATES
            ):
                wrong.setdefault(bucket, []).append(fmt)
    assert not wrong, {key: (len(found), found[:8]) for key, found in wrong.items()}
