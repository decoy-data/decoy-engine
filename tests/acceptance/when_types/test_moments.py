"""The text of a timestamp literal names one fixed moment, the same for the check and each row."""

from __future__ import annotations

import datetime as dt
import warnings
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, run_config_only_checks
from decoy_engine.contracts.value_kind import moment_of
from tests.acceptance.when_types._job import SECRETS, facts, job, masked_rows, run

SEEN = [dt.datetime(2024, 1, 2), dt.datetime(2024, 1, 1), None, dt.datetime(9999, 12, 31)]
PLAIN = pa.array(SEEN, pa.timestamp("ms"))
CODED = pa.DictionaryArray.from_arrays(
    pa.array([0, 1, None, 2]),
    pa.array([d for d in SEEN if d is not None], pa.timestamp("ms")),
    ordered=True,
)


def _config(folder: Path, seen: Any, condition: str, surface: str) -> dict[str, Any]:
    table = pa.table({"seen": seen, "z": SECRETS})
    if surface == "when":
        return job(folder, "parquet", table, condition)
    ops: list[dict[str, Any]] = [{"op": "filter", "expression": condition}]
    if surface == "derive":
        ops = [{"op": "derive", "column": "made", "expression": condition}]
    config = job(folder, "parquet", table, "", transforms=ops)
    config["tables"][0]["columns"][1].update(strategy="passthrough")
    return config


def _chosen(config: dict[str, Any], surface: str) -> list[int]:
    if surface == "when":
        return masked_rows(config, "full_frame")
    kept = run(config, "full_frame").outputs["t"]["z"].to_pylist()
    return [SECRETS.index(z) for z in kept]


@pytest.mark.parametrize("surface", ["when", "filter"])
@pytest.mark.parametrize("seen", [PLAIN, CODED], ids=["plain", "dictionary"])
@pytest.mark.parametrize(
    ("condition", "rows"),
    [
        ("seen in ['2024-01-01', '9999-12-31']", [1, 3]),
        ("seen not in ['2024-01-01', '9999-12-31']", [0, 2]),
        ("seen in ['2024-01-01 00:00:00.0001']", []),
        ("seen < '2024-01-02'", [1]),
        ("not (seen >= '2024-01-02')", [1, 2]),
        ("seen == '00:00 2024-01-02'", [0]),
        ("seen == 'Jan 2 2024'", [0]),
    ],
)
def test_a_filter_and_a_when_choose_the_same_rows(
    condition: str, rows: list[int], seen: Any, surface: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, seen, condition, surface)
    run_config_only_checks(config, sources=facts(config))
    assert _chosen(config, surface) == rows


@pytest.mark.parametrize(
    ("condition", "rows"),
    [
        ("'2024-01-01' < seen < '9999-12-31'", [0]),
        ("seen == ['2024-01-01', '9999-12-31']", [1, 3]),
        ("seen != ['2024-01-01', '9999-12-31']", [0, 2]),
        ("['2024-01-01', '9999-12-31'] == seen", [1, 3]),
        ("['2024-01-01', '9999-12-31'] != seen", [0, 2]),
    ],
)
def test_the_forms_that_only_a_filter_has(condition: str, rows: list[int], tmp_path: Path) -> None:
    config = _config(tmp_path, PLAIN, condition, "filter")
    run_config_only_checks(config, sources=facts(config))
    assert _chosen(config, "filter") == rows


@pytest.mark.parametrize("surface", ["when", "filter", "derive"])
@pytest.mark.parametrize(
    "text",
    ["now", "today", "10:00", "10:00 5", "2014 Jan 9 05:15 FAKE", "2014 Jan 9 05:15 EST", "NaT"],
)
def test_a_text_with_no_fixed_moment_is_refused_and_not_repeated(
    text: str, surface: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, PLAIN, f"seen < '{text}'", surface)
    for call in (
        lambda: run_config_only_checks(config, sources=facts(config)),
        lambda: run(config, "full_frame"),
    ):
        with warnings.catch_warnings(record=True) as warned:
            warnings.simplefilter("always")
            with pytest.raises(PlanCompileError) as caught:
                call()
        assert str(caught.value.code).endswith("literal_type_mismatch")
        assert text not in str(caught.value)
        assert not [w for w in warned if "timezone" in str(w.message) or text in str(w.message)]


def test_a_time_before_the_day_reads_as_the_day_and_the_time() -> None:
    assert moment_of("10:00 AM 2024-01-02") == dt.datetime(2024, 1, 2, 10)
    assert moment_of("10:00 Jan 5") == moment_of("Jan 5 10:00")
