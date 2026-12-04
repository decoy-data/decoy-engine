"""DATE-RANGE-SENTINEL S7 (AT-F3 and the writer half of AT-F2): the fit reads calendar dates.

`compute_distribution_snapshot` and the profiler read Python `datetime.date` cells as calendar
days, so a 9999-12-31 row is counted once instead of being dropped by a nanosecond parse. A
declared sentinel is counted exactly and taken out of the ordinary range and bins."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import pytest

from decoy_engine.profiling._snapshot_values import distribution_snapshot_document
from decoy_engine.profiling.profiler import profile_columns
from decoy_engine.quality.snapshot import compute_distribution_snapshot

FAR = date(9999, 12, 31)


def _frame(cells: list[Any]) -> pd.DataFrame:
    return pd.DataFrame({"d": pd.Series(cells, dtype=object)})


def test_at_f3_snapshot_reports_the_far_maximum_and_counts_the_row_once() -> None:
    snap = compute_distribution_snapshot(_frame([date(2020, 1, 1), FAR]))
    col = snap["columns"]["d"]
    assert col["kind"] == "datetime"
    assert col["non_null_count"] == 2
    assert col["stats"]["min"].startswith("2020-01-01")
    assert col["stats"]["max"].startswith("9999-12-31")
    assert col["stats"]["year_bins"] == [{"year": 2020, "count": 1}, {"year": 9999, "count": 1}]


def test_at_f3_profile_reports_the_far_maximum_in_the_9990s_decade() -> None:
    profile = profile_columns(_frame([date(2020, 1, 1), FAR]), "t").to_dict()
    field = next(f for f in profile["fields"] if f["name"] == "d")
    dist = field["distribution"]
    assert dist["kind"] == "date"
    assert dist["max"] == "9999-12-31"
    assert dist["labels"][-1] == "9990s"
    assert sum(dist["data"]) == 2.0


def test_a_mixed_object_column_is_not_a_date_column() -> None:
    snap = compute_distribution_snapshot(_frame([date(2020, 1, 1), "text", FAR]))
    assert snap["columns"]["d"]["kind"] != "datetime"


def _doc(cells: list[Any], **kw: Any) -> dict[str, Any]:
    return distribution_snapshot_document(
        _frame(cells), include_values=True, preserve_values_by_column={"d": ["9999-12-31"]}, **kw
    )


def test_a_declared_sentinel_is_counted_and_left_out_of_the_ordinary_stats() -> None:
    cells = [date(2020, 1, 1)] * 3 + [date(2021, 6, 1)] * 3 + [FAR] * 4 + [None, None]
    doc = _doc(cells)
    col = doc["columns"]["d"]
    assert doc["schema_version"] == "distribution-snapshot/v2"
    assert doc["value_policy"] == "raw"
    assert col["non_null_count"] == 10 and col["null_count"] == 2
    assert col["stats"]["sentinels"] == [{"date": "9999-12-31", "count": 4}]
    assert col["stats"]["max"].startswith("2021-06-01")
    assert col["stats"]["year_bins"] == [
        {"start_year": 2020, "end_year": 2020, "count": 3},
        {"start_year": 2021, "end_year": 2021, "count": 3},
    ]


def test_an_absent_declared_date_is_recorded_with_a_zero_count() -> None:
    doc = _doc([date(2020, 1, 1)] * 5)
    assert doc["columns"]["d"]["stats"]["sentinels"] == [{"date": "9999-12-31", "count": 0}]


def test_an_all_sentinel_column_keeps_only_the_block() -> None:
    doc = _doc([FAR] * 5 + [None])
    col = doc["columns"]["d"]
    assert col["kind"] == "datetime" and col["non_null_count"] == 5
    assert col["stats"] == {"sentinels": [{"date": "9999-12-31", "count": 5}]}


def test_an_all_null_column_records_the_declaration_with_zero() -> None:
    frame = pd.DataFrame({"d": pd.Series([pd.NaT] * 4, dtype="datetime64[ns]")})
    doc = distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"d": ["9999-12-31"]}
    )
    col = doc["columns"]["d"]
    assert col["kind"] == "empty"
    assert col["stats"] == {"sentinels": [{"date": "9999-12-31", "count": 0}]}


def test_a_datetime64_column_matches_by_calendar_day() -> None:
    frame = pd.DataFrame(
        {"d": pd.to_datetime(["2020-05-05 10:00", "2020-05-05 23:00", "2021-01-01 00:00"])}
    )
    doc = distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"d": ["2020-05-05"]}
    )
    stats = doc["columns"]["d"]["stats"]
    assert stats["sentinels"] == [{"date": "2020-05-05", "count": 2}]
    assert stats["min"].startswith("2021-01-01") and stats["max"].startswith("2021-01-01")


def test_a_default_fit_has_no_block_and_no_extra_key() -> None:
    snap = compute_distribution_snapshot(_frame([date(2020, 1, 1)] * 2))
    assert "sentinels" not in snap["columns"]["d"]["stats"]
    assert snap["schema_version"] == "distribution-snapshot/v1"


# ---- refusals: nothing is written, nothing quotes a value --------------------------------------


def test_a_redacted_fit_refuses_the_option_before_any_document_exists() -> None:
    with pytest.raises(ValueError) as caught:
        distribution_snapshot_document(
            _frame([date(2020, 1, 1)] * 5),
            include_values=False,
            preserve_values_by_column={"d": ["9999-12-31"]},
        )
    assert "include_values" in str(caught.value)
    assert "9999" not in str(caught.value)


@pytest.mark.parametrize(
    "declared",
    [
        {"nope": ["9999-12-31"]},
        {"d": ["9999-13-31"]},
        {"d": "9999-12-31"},
        {"d": []},
        {"d": [20200101]},
        ["d"],
    ],
)
def test_a_bad_declaration_is_refused_value_free(declared: Any) -> None:
    with pytest.raises((ValueError, TypeError)) as caught:
        distribution_snapshot_document(
            _frame([date(2020, 1, 1)] * 5), include_values=True, preserve_values_by_column=declared
        )
    assert "9999" not in str(caught.value) and "20200101" not in str(caught.value)


def test_a_declaration_on_a_text_column_is_refused() -> None:
    frame = pd.DataFrame({"d": ["a", "b", "c"]})
    with pytest.raises(ValueError) as caught:
        distribution_snapshot_document(
            frame, include_values=True, preserve_values_by_column={"d": ["9999-12-31"]}
        )
    assert "9999" not in str(caught.value)


def test_compute_takes_the_same_keyword() -> None:
    snap = compute_distribution_snapshot(
        _frame([date(2020, 1, 1)] * 5 + [FAR]), preserve_values_by_column={"d": ["9999-12-31"]}
    )
    assert snap["columns"]["d"]["stats"]["sentinels"] == [{"date": "9999-12-31", "count": 1}]
    assert snap["schema_version"] == "distribution-snapshot/v2"
