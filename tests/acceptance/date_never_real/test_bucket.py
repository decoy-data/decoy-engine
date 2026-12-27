"""`bucket_perturb` never writes the source's own day, on every route.

The result stays in the week, month or quarter, and every other day of it can come out.
"""

from __future__ import annotations

import calendar
import datetime as dt
from collections import Counter
from pathlib import Path

import pyarrow as pa
import pytest

from tests.acceptance.date_never_real._support import FORMAT, column, masked, route_kwargs, text
from tests.acceptance.key_purposes._run import run

ROUTES = ("full_frame", "sequential", "chunked", "out_of_core")
BUCKETS = ("week", "month", "quarter")


def _bucket(day: dt.date, bucket: str) -> list[dt.date]:
    """The days of the bucket that holds `day`, by the calendar."""
    if bucket == "week":
        monday = day - dt.timedelta(days=day.isoweekday() - 1)
        return [monday + dt.timedelta(days=i) for i in range(7)]
    months = [day.month]
    if bucket == "quarter":
        first = {1: 1, 2: 1, 3: 1, 4: 4, 5: 4, 6: 4, 7: 7, 8: 7, 9: 7}.get(day.month, 10)
        months = [first, first + 1, first + 2]
    return [
        dt.date(day.year, month, number)
        for month in months
        for number in range(1, calendar.monthrange(day.year, month)[1] + 1)
    ]


# Two whole leap and non-leap years on both sides of a year end, so every week, month and quarter
# edge is here, 29 February included.
DAYS = [dt.date(2023, 1, 1) + dt.timedelta(days=i) for i in range(366 + 365 + 7)]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("bucket", BUCKETS)
def test_every_date_moves_inside_its_bucket(bucket: str, route: str, tmp_path: Path) -> None:
    columns = [column("d", "bucket_perturb", bucket=bucket, date_format=FORMAT)]
    out = run(tmp_path, {"t": (pa.table({"d": text(DAYS)}), columns)}, **_kwargs(route)).outputs[
        "t"
    ]
    for before, cell in zip(DAYS, out["d"].to_pylist(), strict=True):
        after = dt.date.fromisoformat(cell)
        assert after != before
        assert after in _bucket(before, bucket)


def _kwargs(route: str) -> dict[str, object]:
    return route_kwargs(route, chunk_rows=200)


@pytest.mark.parametrize("bucket", BUCKETS)
def test_a_date_typed_column_moves_as_its_text_does(bucket: str, tmp_path: Path) -> None:
    typed = masked(
        tmp_path / "typed",
        pa.table({"d": pa.array(DAYS, pa.date32())}),
        [column("d", "bucket_perturb", bucket=bucket)],
    )
    written = masked(
        tmp_path / "text",
        pa.table({"d": text(DAYS)}),
        [column("d", "bucket_perturb", bucket=bucket, date_format=FORMAT)],
    )
    assert [day.isoformat() for day in typed["d"].to_pylist()] == written["d"].to_pylist()


@pytest.mark.parametrize(
    ("day", "bucket", "others"),
    [
        (dt.date(2024, 2, 29), "month", 28),
        (dt.date(2023, 2, 1), "month", 27),
        (dt.date(2024, 12, 31), "week", 6),
        (dt.date(2024, 1, 1), "quarter", 90),
    ],
)
def test_every_other_day_of_the_bucket_has_the_same_chance(
    day: dt.date, bucket: str, others: int, tmp_path: Path
) -> None:
    """One date written 20,000 ways (the time of day differs), so each cell draws on its own.

    The limit is the mean of a chi-square with `others - 1` degrees of freedom plus six standard
    deviations."""
    cells = [
        f"{day.isoformat()} {s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}" for s in range(20_000)
    ]
    out = masked(
        tmp_path,
        pa.table({"d": cells}),
        [column("d", "bucket_perturb", bucket=bucket, date_format="%Y-%m-%d %H:%M:%S")],
    )
    seen = Counter(cell[:10] for cell in out["d"].to_pylist())
    assert set(seen) == {d.isoformat() for d in _bucket(day, bucket)} - {day.isoformat()}
    assert len(seen) == others
    expected = len(cells) / others
    spread = sum((count - expected) ** 2 / expected for count in seen.values())
    assert spread < (others - 1) + 6 * (2 * (others - 1)) ** 0.5


def test_a_month_only_format_in_a_quarter_can_repeat_its_month(tmp_path: Path) -> None:
    """The format writes no day, so another day of the same month reads as the source."""
    cells = [f"{year}-{month:02}" for year in range(1700, 2200) for month in range(1, 13)]
    out = masked(
        tmp_path,
        pa.table({"d": cells}),
        [column("d", "bucket_perturb", bucket="quarter", date_format="%Y-%m")],
    )["d"].to_pylist()
    same = sum(a == b for a, b in zip(cells, out, strict=True)) / len(cells)
    assert 0.30 < same < 0.36
