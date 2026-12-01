"""DATE-SHIFT-FORMAT S1: `date_shift` shifts each zoned text cell in its own UTC offset.

A zoned text cell keeps the UTC offset it was written with, so its output depends on that cell
(and its `group_by` anchor) only, never on the cells that share its batch or chunk. Expected
strings are literals, never the output under test.
"""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.transforms.dates._days import _parse_text
from tests.parity.date_range._routes import column, config, run_route
from tests.parity.date_range.test_date_range_sentinel import refusal

ZONED = "%Y-%m-%d %H:%M %Z"
OFFSET = "%Y-%m-%d %H:%M %z"
ISO_OFFSET = "%Y-%m-%dT%H:%M:%S%z"
NY_WINTER = "2024-03-05 12:00 America/New_York"
PARIS = "2024-03-25 12:00 Europe/Paris"
NY_SUMMER = "2024-07-05 12:00 America/New_York"
# The three probed cells shifted by +10 days, in the offset each was written with.
NY_WINTER_OUT = "2024-03-15 12:00 UTC-05:00"
PARIS_OUT = "2024-04-04 12:00 UTC+01:00"
NY_SUMMER_OUT = "2024-07-15 12:00 UTC-04:00"


def _run(
    tmp_path: Path,
    cells: list[Any],
    fmt: str,
    *,
    route: str = "full_frame",
    chunk: int = 2,
    days: tuple[int, int] = (10, 10),
    quarantine: Path | None = None,
    extra: dict[str, Any] | None = None,
    refs: list[str] | None = None,
) -> list[Any]:
    provider = {"min_days": days[0], "max_days": days[1], "date_format": fmt, **(extra or {})}
    table = pa.table(
        {
            "d": pa.array(cells, pa.string()),
            "ref": pa.array(refs or [f"r{i}" for i in range(len(cells))]),
        }
    )
    cfg = config(
        tmp_path, table, strategy="date_shift", provider_config=provider, quarantine=quarantine
    )
    return column(run_route(route, cfg, table, chunk=chunk))


def test_each_cell_equals_itself_alone(tmp_path: Path) -> None:
    cells = [NY_WINTER, PARIS, NY_SUMMER]
    mixed = _run(tmp_path, cells, ZONED)
    assert mixed == [NY_WINTER_OUT, PARIS_OUT, NY_SUMMER_OUT]
    alone = [_run(tmp_path, [cell], ZONED)[0] for cell in cells]
    assert alone == mixed


def test_one_zone_two_offsets_keeps_each_source_offset(tmp_path: Path) -> None:
    got = _run(tmp_path, [NY_WINTER, NY_SUMMER], ZONED)
    assert got == [NY_WINTER_OUT, NY_SUMMER_OUT]


@pytest.mark.parametrize(
    ("fmt", "cells", "want"),
    [
        (
            OFFSET,
            ["2024-03-05 12:00 +0100", "2024-03-05 12:00 -0500"],
            ["2024-03-15 12:00 +0100", "2024-03-15 12:00 -0500"],
        ),
        (
            ISO_OFFSET,
            ["2024-03-05T12:00:00+0100", "2024-03-05T12:00:00-0500"],
            ["2024-03-15T12:00:00+0100", "2024-03-15T12:00:00-0500"],
        ),
    ],
)
def test_mixed_fixed_offsets_keep_their_offset(
    tmp_path: Path, fmt: str, cells: list[str], want: list[str]
) -> None:
    assert _run(tmp_path, cells, fmt) == want
    assert [_run(tmp_path, [c], fmt)[0] for c in cells] == want


def test_a_time_only_cell_in_a_mixed_iso_batch_is_a_format_error(tmp_path: Path) -> None:
    cells = ["2024-03-05T12:00:00+0100", "2024-03-05T12:00:00-0500", "12:30"]
    quarantine = tmp_path / "q.jsonl"
    full = _run(tmp_path, cells, ISO_OFFSET, quarantine=quarantine)
    assert full == ["2024-03-15T12:00:00+0100", "2024-03-15T12:00:00-0500"]
    assert len(quarantine.read_text().splitlines()) == 1
    # The chunked route fails closed on a row error: the whole input, one row per chunk, ends in
    # one format_error for the time-only cell, as the full-frame route reports it.
    with pytest.raises(RowErrorsFailedError) as caught:
        _run(tmp_path, cells, ISO_OFFSET, route="chunked", chunk=1)
    assert [r.trigger for r in caught.value.records] == ["format_error"]


def test_parse_text_reparses_an_object_batch_cell_by_cell(monkeypatch: pytest.MonkeyPatch) -> None:
    # pandas 1.5.3 reparses a mixed-offset batch without the declared format, so a time-only
    # cell gets today's date. Patch that batch result in; the cell alone keeps the format.
    real = pd.to_datetime
    wrong = pd.Timestamp("2024-01-01 12:30", tz=dt.timezone.utc)

    def fake(arg: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(arg, pd.Series) and len(arg) > 1:
            return pd.Series([wrong, wrong], index=arg.index, dtype=object)
        return real(arg, *args, **kwargs)

    monkeypatch.setattr(pd, "to_datetime", fake)
    parsed = _parse_text(pd.Series(["12:30", "2024-03-05T12:00:00+0100"]), ISO_OFFSET)
    assert bool(parsed.isna().iloc[0])
    assert not bool(parsed.isna().iloc[1])


def test_null_unparseable_clock_and_dst_cells_in_a_mixed_column(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    neighbor = "2024-03-05 12:00 Europe/Paris"
    dst_gap = "2024-03-10 02:30 America/New_York"
    cells = [NY_WINTER, None, "junk", "now", "today", dst_gap, neighbor]
    quarantine = tmp_path / "q.jsonl"
    with caplog.at_level(logging.DEBUG):
        got = _run(tmp_path, cells, ZONED, quarantine=quarantine)
        exc = refusal("full_frame", _cfg_for(tmp_path, cells), _table_for(cells))
    alone = _run(tmp_path, [neighbor], ZONED)
    assert got == [NY_WINTER_OUT, None, alone[0]]
    assert alone == ["2024-03-15 12:00 UTC+01:00"]
    assert len(quarantine.read_text().splitlines()) == 4
    assert isinstance(exc, RowErrorsFailedError)
    seen = [str(exc), *(r.reason for r in exc.records), *(r.getMessage() for r in caplog.records)]
    assert len(exc.records) == 4
    assert {r.reason for r in exc.records} == {"value is not a parseable date under date_shift"}
    for text in seen:
        for forbidden in ("junk", "now", "today", "2024-03-10", "New_York", "Paris"):
            assert forbidden not in text.replace("under date_shift", "")


def _table_for(cells: list[Any]) -> pa.Table:
    return pa.table(
        {"d": pa.array(cells, pa.string()), "ref": pa.array([f"r{i}" for i in range(len(cells))])}
    )


def _cfg_for(tmp_path: Path, cells: list[Any]) -> dict[str, Any]:
    provider = {"min_days": 10, "max_days": 10, "date_format": ZONED}
    return config(tmp_path, _table_for(cells), strategy="date_shift", provider_config=provider)


def _day_shift(source: str, out: str, fmt: str) -> int:
    parse = dt.datetime.strptime
    return (parse(out, fmt).date() - parse(source, fmt).date()).days


def test_group_by_anchor_spans_offsets(tmp_path: Path) -> None:
    src = ["2024-03-05 12:00 +0100", "2024-03-06 12:00 -0500", "2024-03-07 12:00 +0100"]
    refs = ["p1", "p1", "p2"]
    extra = {"group_by": "ref"}
    got = _run(tmp_path, src, OFFSET, days=(-30, 30), extra=extra, refs=refs)
    shifts = [_day_shift(s, g, OFFSET) for s, g in zip(src, got, strict=True)]
    assert shifts[0] == shifts[1]
    lone = _run(tmp_path, src[2:], OFFSET, days=(-30, 30), extra=extra, refs=["p2"])
    assert _day_shift(src[2], lone[0], OFFSET) == shifts[2]
    assert got[0].endswith("+0100") and got[1].endswith("-0500")


def test_preserve_values_sentinel_with_mixed_offsets(tmp_path: Path) -> None:
    src = ["2024-03-05 12:00 +0100", "2024-04-01 12:00 +0100", "2024-04-02 12:00 -0500"]
    got = _run(tmp_path, src, OFFSET, extra={"preserve_values": ["2024-03-05"]})
    assert got == [src[0], "2024-04-11 12:00 +0100", "2024-04-12 12:00 -0500"]


def test_one_offset_and_naive_bytes_unchanged(tmp_path: Path) -> None:
    one_offset = _run(tmp_path, [NY_WINTER, "2024-03-06 09:30 America/New_York"], ZONED)
    assert one_offset == [NY_WINTER_OUT, "2024-03-16 09:30 UTC-05:00"]
    naive = _run(tmp_path, ["2024-03-05", "2024-12-31"], "%Y-%m-%d")
    assert naive == ["2024-03-15", "2025-01-10"]


def test_a_typed_zoned_timestamp_keeps_its_named_zone(tmp_path: Path) -> None:
    ny = dt.timezone(dt.timedelta(hours=-5))
    cells = [dt.datetime(2024, 3, 5, 12, 0, tzinfo=ny)]
    table = pa.table(
        {"d": pa.array(cells, pa.timestamp("us", tz="America/New_York")), "ref": ["r0"]}
    )
    provider = {"min_days": 10, "max_days": 10}
    cfg = config(tmp_path, table, strategy="date_shift", provider_config=provider)
    got = column(run_route("full_frame", cfg, table))
    assert str(got[0].tzinfo) == "America/New_York"
    assert (got[0].year, got[0].month, got[0].day, got[0].hour) == (2024, 3, 15, 12)
