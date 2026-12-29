"""Every other pair of types in a `when:`: it works as written, or it is refused with the edit."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, reasons, run_config_only_checks
from tests.acceptance.when_types._job import ROUTES, facts, job, masked_rows, run, table_of

UTC = dt.timezone.utc
DAYS = [dt.date(2024, 1, 1), dt.date(2024, 1, 2), None, dt.date(9999, 12, 31)]
MOMENTS = [None if d is None else dt.datetime(d.year, d.month, d.day) for d in DAYS]
DATE32 = table_of(pa.array(DAYS, pa.date32()))
DATE64 = table_of(pa.array(DAYS, pa.date64()))
NAIVE = table_of(pa.array(MOMENTS, pa.timestamp("ms")))
ZONED = table_of(
    pa.array([m and m.replace(tzinfo=UTC) for m in MOMENTS], pa.timestamp("ms", tz="UTC"))
)
FLAGS = table_of(pa.array([True, False, None, True]))
WORDS = table_of(pa.array(["True", "no", None, "True"]))
TIMES = table_of(pa.array([dt.time(h) for h in (1, 2, 3, 4)]))
BYTES = table_of(pa.array([b"a", b"b", None, b"d"]))
NUMBERS = table_of(pa.array([1, 0, None, 7]))

# The same condition selects the same rows on a date and on a timestamp with no time zone.
DAY_CONDITIONS = [
    ("k == '2024-01-02'", [1]),
    ("'2024-01-02' == k", [1]),
    ("k != '2024-01-02'", [0, 2, 3]),
    ("k < '2024-01-02'", [0]),
    ("k <= '2024-01-02'", [0, 1]),
    ("k > '2024-01-02'", [3]),
    ("k >= '2024-01-02'", [1, 3]),
    ("'2024-01-02' > k", [0]),
    ("k in ['2024-01-02', '9999-12-31']", [1, 3]),
    ("k in ['2024-01-02']", [1]),
    ("k not in ['2024-01-02', '9999-12-31']", [0, 2]),
    ("not k == '2024-01-02'", [0, 2, 3]),
    ("not (k in ['2024-01-02'])", [0, 2, 3]),
    ("k == '2024-01-02' or z == 's0'", [0, 1]),
    ("k >= '2024-01-01' and k < '2024-01-02'", [0]),
    ("source.`k` == '9999-12-31'", [3]),
]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("table", [DATE32, DATE64, NAIVE], ids=["date32", "date64", "timestamp"])
@pytest.mark.parametrize(("when", "rows"), DAY_CONDITIONS)
def test_a_quoted_day_selects_its_rows(
    when: str, rows: list[int], table: pa.Table, route: str, tmp_path: Path
) -> None:
    config = job(tmp_path, "parquet", table, when, edge=route == "sequential")
    run_config_only_checks(config, sources=facts(config))
    assert masked_rows(config, route) == rows


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("table", "when", "rows"),
    [
        (ZONED, "k == '2024-01-02 00:00:00+00:00'", [1]),
        (ZONED, "k == '2024-01-02T01:00:00+01:00'", [1]),
        (ZONED, "k in ['2024-01-02 00:00:00Z', '9999-12-31 00:00:00Z']", [1, 3]),
        (NAIVE, "k == '2024-01-02 00:00:00'", [1]),
        (FLAGS, "k == True", [0, 3]),
        (FLAGS, "k == 1", [0, 3]),
        (WORDS, "k == 'True'", [0, 3]),
        (NUMBERS, "k == True", [0]),
    ],
)
def test_the_other_working_pairs(
    table: pa.Table, when: str, rows: list[int], route: str, tmp_path: Path
) -> None:
    config = job(tmp_path, "parquet", table, when, edge=route == "sequential")
    run_config_only_checks(config, sources=facts(config))
    assert masked_rows(config, route) == rows


def test_a_number_beside_a_date_keeps_both_comparisons(tmp_path: Path) -> None:
    table = DATE32.append_column("n", pa.array([2**53 + 1, 2**53, None, 1]))
    when = f"k == '2024-01-01' and n == {2**53 + 1} or n == True and k in ['9999-12-31']"
    assert masked_rows(job(tmp_path, "parquet", table, when), "full_frame") == [0, 3]


REFUSED: list[tuple[pa.Table, str, str]] = [
    (DATE32, "k == '2024-01-02 10:00'", "YYYY-MM-DD."),
    (DATE32, "k == '2024-02-30'", "YYYY-MM-DD."),
    (DATE32, "k == '01/02/2024'", "YYYY-MM-DD."),
    (DATE32, "k == '20240102'", "YYYY-MM-DD."),
    (DATE32, "k == '2024-W01-2'", "YYYY-MM-DD."),
    (DATE32, "k >= ''", "YYYY-MM-DD."),
    (DATE32, "k == 20240102", "YYYY-MM-DD."),
    (DATE32, "k in ['2024-01-02', 'x']", "YYYY-MM-DD."),
    (DATE64, "k == True", "YYYY-MM-DD."),
    (NAIVE, "k == 'someday'", "Write it in quotes"),
    (NAIVE, "k == ''", "Write it in quotes"),
    (NAIVE, "k > 5", "Write it in quotes"),
    (NAIVE, "k == '2024-01-02 00:00:00+00:00'", "Remove the offset"),
    (ZONED, "k == '2024-01-02'", "Add the offset"),
    (ZONED, "k in ['2024-01-02']", "Add the offset"),
    (WORDS, "k == True", "Write the word in quotes"),
    (WORDS, "k in ['no', False]", "Write the word in quotes"),
    (FLAGS, "k == 'True'", "without quotes"),
    (FLAGS, "k not in ['no']", "without quotes"),
    (TIMES, "k == '01:00:00'", "Use another column"),
    (TIMES, "k == 1", "Use another column"),
    (BYTES, "k == 'a'", "Use another column"),
    (BYTES, "k == True", "Use another column"),
]


def _assert_refused(call: Any, edit: str, when: str) -> None:
    with pytest.raises(PlanCompileError) as caught:
        call()
    error = caught.value
    assert error.code == "when_literal_type_mismatch"
    assert (error.path, error.reference) == ("tables.t.columns.z.when", "k")
    assert edit in str(error)
    assert str(error) == str(reasons.type_problem_text(error.problem))
    assert when not in str(error)
    assert error.__cause__ is None and error.__context__ is None


@pytest.mark.parametrize("route", ["validate", *ROUTES])
@pytest.mark.parametrize(("table", "when", "edit"), REFUSED)
def test_a_pair_that_cannot_work_is_refused_with_the_edit(
    table: pa.Table, when: str, edit: str, route: str, tmp_path: Path
) -> None:
    config = job(tmp_path, "parquet", table, when, edge=route == "sequential")
    if route == "validate":
        _assert_refused(lambda: run_config_only_checks(config, sources=facts(config)), edit, when)
    else:
        _assert_refused(lambda: run(config, route), edit, when)


def test_a_csv_column_with_true_is_refused_without_a_schema(tmp_path: Path) -> None:
    config = job(tmp_path, "csv", WORDS, "k == True")
    _assert_refused(lambda: run_config_only_checks(config), "Write the word in quotes", "k == True")


def test_a_derived_column_follows_the_same_rule(tmp_path: Path) -> None:
    """The type of a derived column shows in its values only."""
    ops = [{"op": "derive", "column": "k", "expression": "n > 0"}]
    table = pa.table({"n": [1, 0, 2, 0], "z": ["s0", "s1", "s2", "s3"]})
    assert masked_rows(
        job(tmp_path, "parquet", table, "k == True", transforms=ops), "full_frame"
    ) == [0, 2]
    wrong = job(tmp_path, "parquet", table, "k == 'True'", transforms=ops)
    _assert_refused(lambda: run(wrong, "full_frame"), "without quotes", "k == 'True'")
