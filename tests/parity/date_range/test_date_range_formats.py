"""Round 2 review: under an explicit format the far-date reader agrees with pandas.

`mixed` and `ISO8601` are refused for date_shift, so every format here is a `strptime` pattern.
The table checks the verdict on each token against pandas itself: a token pandas holds is a date, a
token pandas rejects as out of bounds is a far date the job refuses, and any other failure is a
malformed cell that stays a format error.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pandas as pd
import pyarrow as pa
import pytest
from pandas.errors import OutOfBoundsDatetime

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.plan import PlanCompileError
from decoy_engine.transforms.dates._days import _out_of_bounds, _parse_text
from tests.parity.date_range._routes import column, config, run_route, source_table
from tests.parity.date_range.test_date_range_review1 import EMPTY, narrow_text_range
from tests.parity.date_range.test_date_range_sentinel import assert_refused, refusal

Verdict = Literal["date", "far", "malformed"]

# (date_format, token, verdict pandas gives without coerce)
TABLE: list[tuple[str, str, Verdict]] = [
    ("%Y-%m-%d", "2024-03-05", "date"),
    ("%Y-%m-%d", "9999-12-31", "far"),
    ("%Y-%m-%d", "1600-01-01", "far"),
    ("%Y-%m-%d", "0001-01-01", "far"),
    ("%Y-%m-%d", "1", "malformed"),
    ("%Y-%m-%d", "2024-13-45", "malformed"),
    ("%m/%d/%Y", "12/31/9999", "far"),
    ("%m/%d/%Y", "03/05/2024", "date"),
    ("%Y-%m", "9999-01", "far"),
    ("%Y-%m", "1677-09", "far"),
    ("%Y-%m", "2024-03", "date"),
    ("%Y%m%d", "99991231", "far"),
    ("%d %b %Y", "31 Dec 9999", "far"),
    ("%B %d, %Y", "December 31, 9999", "far"),
    ("%Y-%m-%d %H:%M:%S", "9999-12-31 23:59:59", "far"),
    ("%Y-%m-%d %H:%M:%S.%f", "9999-12-31 23:59:59.123456", "far"),
    ("%Y-%m-%d %z", "9999-12-31 +0100", "far"),
    ("%Y-%m-%d %z", "2024-03-05 +0100", "date"),
    ("%Y-%m-%d", "9999Q1", "malformed"),
]


def pandas_verdict(text: str, fmt: str) -> Verdict:
    try:
        pd.to_datetime(pd.Series([text]), format=fmt)
    except OutOfBoundsDatetime:
        return "far"
    except ValueError:
        return "malformed"
    return "date"


def engine_verdict(text: str, fmt: str) -> Verdict:
    parsed = _parse_text(pd.Series([text]), fmt)
    if not parsed.isna().iloc[0]:
        return "date"
    return "far" if _out_of_bounds(text, fmt) else "malformed"


@pytest.mark.parametrize(("fmt", "text", "expected"), TABLE)
def test_the_far_date_verdict_equals_pandas(fmt: str, text: str, expected: Verdict) -> None:
    assert pandas_verdict(text, fmt) == expected
    assert engine_verdict(text, fmt) == expected


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
@pytest.mark.parametrize(
    ("fmt", "text"),
    [(f, t) for f, t, v in TABLE if v == "far" and "%z" not in f and f != "%Y-%m"],
)
def test_a_far_date_refuses_the_whole_job(tmp_path: Path, route: str, fmt: str, text: str) -> None:
    table = source_table([text], pa.string())
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config={"min_days": -30, "max_days": 30, "date_format": fmt},
        quarantine=tmp_path / "q.jsonl",
    )
    assert_refused(refusal(route, cfg, table), strategy="date_shift")


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
def test_a_month_only_format_is_refused_at_compile(tmp_path: Path, route: str) -> None:
    table = source_table(["2024-03"], pa.string())
    provider_config = {"min_days": -30, "max_days": 30, "date_format": "%Y-%m"}
    cfg = config(tmp_path, table, strategy="date_shift", provider_config=provider_config)
    with pytest.raises(PlanCompileError) as exc:
        run_route(route, cfg, table)
    assert exc.value.code == "date_shift_date_format_unsupported"


@pytest.mark.parametrize("route", ["full_frame", "chunked"])
def test_a_malformed_cell_stays_a_format_error_with_an_empty_compute_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    narrow_text_range(monkeypatch)
    table = source_table(["9999-12-31", "1"], pa.string())
    cfg = config(tmp_path, table, strategy="date_shift", provider_config=EMPTY)
    assert isinstance(refusal(route, cfg, table), RowErrorsFailedError)


def test_a_malformed_cell_is_quarantined_not_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The chunked route has no quarantine and fails closed on any row error, so the full-frame
    # route carries this case alone; the test above covers chunked.
    narrow_text_range(monkeypatch)
    quarantine = tmp_path / "q.jsonl"
    table = source_table(["9999-12-31", "1"], pa.string())
    cfg = config(
        tmp_path, table, strategy="date_shift", provider_config=EMPTY, quarantine=quarantine
    )
    assert column(run_route("full_frame", cfg, table)) == ["9999-12-31"]
    assert quarantine.exists()
