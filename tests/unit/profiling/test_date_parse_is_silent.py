"""No library warning about a date prints the cell. All values are made up.

pandas warns about an unknown time zone, or about a day-first guess, with the whole cell in its text.
Each entry point runs in its own process and its stderr is read, because pytest records warnings.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pandas as pd
import pytest

from decoy_engine.contracts import calendar_dates, snapshot_columns
from decoy_engine.internal import pandas_compat
from decoy_engine.profiling import _distributions, sentinels
from decoy_engine.transforms.dates import _days

CELL = "2014 Jan 9 05:15 FAKE"

_SETUP = """
import sys, warnings
import pandas as pd
warnings.simplefilter("always")
CELL = "2014 Jan 9 05:15 FAKE"
frame = pd.DataFrame({"end_date": [CELL] * 30, "memo": [CELL, "x"] * 15, "born": [CELL] * 30})
"""
_SCAN = """
from decoy_engine.profiling import scan_sources, starter_config
frame.to_csv(sys.argv[1], index=False)
source = {"type": "file", "format": "csv", "path": sys.argv[1], "has_header": True}
starter_config(scan_sources({"t": source}))
"""
_FIT = """
from decoy_engine.profiling import distribution_snapshot_document
distribution_snapshot_document(frame)
distribution_snapshot_document(frame, include_values=True)
"""
_POST_SCAN = """
from decoy_engine.verification.postmask.runner import run_post_mask
columns = [{"name": c, "strategy": "passthrough"} for c in frame]
run_post_mask({"t": frame}, {"t": frame.copy()}, config={"tables": [{"name": "t", "columns": columns}]})
"""


@pytest.mark.parametrize("body", [_SCAN, _FIT, _POST_SCAN], ids=["scan", "fit", "post-scan"])
def test_no_entry_point_prints_a_date_cell(tmp_path: Path, body: str) -> None:
    done = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", _SETUP + body, str(tmp_path / "t.csv")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "FAKE" not in done.stderr + done.stdout


_COLUMN = pd.Series([CELL, "2014 Jan 10 05:15"])
_SITES = {
    "fit dates": lambda: pandas_compat.utc_naive_datetimes(_COLUMN),
    "snapshot dates": lambda: snapshot_columns.utc_naive_datetimes(_COLUMN),
    "snapshot wall clock": lambda: snapshot_columns._wall_clock(_COLUMN),
    "chart": lambda: _distributions._distribution_date(_COLUMN),
    "sentinel": lambda: sentinels._to_date(CELL),
    "date shift without a format": lambda: _days._parse_text(_COLUMN, None),
}


@pytest.mark.parametrize("site", list(_SITES))
def test_a_date_site_reads_the_cell_without_a_warning(site: str) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        got = _SITES[site]()
    assert got is not None


def test_the_reader_gives_what_pandas_gives() -> None:
    cells = pd.Series(["2020-01-31", "31/12/2020", None, "word"])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        plain = pd.to_datetime(cells, errors="coerce")
        fixed = pd.to_datetime(cells, format="%Y-%m-%d", errors="coerce")
    pd.testing.assert_series_equal(calendar_dates.parse_source_dates(cells), plain)
    pd.testing.assert_series_equal(
        calendar_dates.parse_source_dates(cells, format="%Y-%m-%d"), fixed
    )
    with pytest.raises(ValueError):
        calendar_dates.parse_source_dates(cells, format="%Y-%m-%d", errors="raise")


def test_a_second_parse_waits_for_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """The filters are process-wide, so two parses at once could undo each other's."""
    inside: list[str] = []
    entered, leave = threading.Event(), threading.Event()

    def slow(values: pd.Series, **_: object) -> pd.Series:
        inside.append(str(values.iloc[0]))
        entered.set()
        assert leave.wait(10)
        return values

    monkeypatch.setattr(calendar_dates.pd, "to_datetime", slow)
    first, second = (
        threading.Thread(target=calendar_dates.parse_source_dates, args=(pd.Series([name]),))
        for name in ("first", "second")
    )
    first.start()
    assert entered.wait(10)
    second.start()
    second.join(0.3)
    assert inside == ["first"]
    leave.set()
    first.join(10)
    second.join(10)
    assert inside == ["first", "second"]


def test_two_threads_do_not_undo_each_others_filter() -> None:
    seen: list[str] = []
    parsed: list[int] = []

    def parse() -> None:
        for _ in range(60):
            parsed.append(len(calendar_dates.parse_source_dates(_COLUMN)))

    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.showwarning = lambda message, *_a, **_k: seen.append(str(message))
        threads = [threading.Thread(target=parse) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert (seen, len(parsed)) == ([], 480)


@pytest.mark.parametrize(
    ("cell", "date_format", "kind"),
    [
        ("SYNTHETIC BAD DATE", "%Y-%m-%d", ValueError),
        ("SYNTHETIC BAD DATE", None, ValueError),
        ("9999-12-31", "%Y-%m-%d", pd.errors.OutOfBoundsDatetime),
    ],
)
def test_a_parse_error_keeps_its_class_and_no_cell(
    cell: str, date_format: str | None, kind: type[Exception]
) -> None:
    with pytest.raises(kind) as caught:
        calendar_dates.parse_source_dates(pd.Series([cell]), format=date_format, errors="raise")
    assert str(caught.value) == "a source cell cannot be read as a date"
    assert (caught.value.__cause__, caught.value.__context__) == (None, None)
