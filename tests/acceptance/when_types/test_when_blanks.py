"""An empty cell gives one answer in every storage form of a date or a timestamp.

The answer is that of a plain `datetime64` column: only `!=`, `not in` and `not (...)` select it.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._when_gate import _eval_predicate
from tests.acceptance.when_types._job import ROUTES, SECRETS, job, masked_rows

DAYS = [dt.date(2024, 1, 1), dt.date(2024, 1, 2), None, dt.date(2024, 1, 3)]
MOMENTS = [None if d is None else dt.datetime(d.year, d.month, d.day) for d in DAYS]
_NAIVE = pd.Series(pd.to_datetime(MOMENTS)).astype("datetime64[us]")
_ZONED = _NAIVE.dt.tz_localize("UTC")


def _arrow(values: Any, kind: pa.DataType) -> pd.Series:
    return pd.Series(pd.array(values, dtype=pd.ArrowDtype(kind)))


FORMS: dict[str, pd.Series] = {
    "datetime64": _NAIVE,
    "datetime objects": pd.Series(MOMENTS, dtype=object),
    "arrow timestamp": _arrow(MOMENTS, pa.timestamp("us")),
    "date objects": pd.Series(DAYS, dtype=object),
    "arrow date32": _arrow(DAYS, pa.date32()),
    "arrow date64": _arrow(DAYS, pa.date64()),
    "datetime64 with a zone": _ZONED,
    "arrow timestamp with a zone": _arrow(list(_ZONED), pa.timestamp("us", tz="UTC")),
}
# {D} is the second day. Rows 0 to 3 hold days 1, 2, empty and 3; `z` holds s0 to s3.
CONDITIONS = {
    "k == {D}": [1],
    "{D} == k": [1],
    "k != {D}": [0, 2, 3],
    "{D} != k": [0, 2, 3],
    "k in [{D}]": [1],
    "k not in [{D}]": [0, 2, 3],
    "k < {D}": [0],
    "k <= {D}": [0, 1],
    "k > {D}": [3],
    "k >= {D}": [1, 3],
    "{D} > k": [0],
    "not (k == {D})": [0, 2, 3],
    "not (k != {D})": [1],
    "not (k in [{D}])": [0, 2, 3],
    "not (k not in [{D}])": [1],
    "not (k < {D})": [1, 2, 3],
    "not (k >= {D})": [0, 2],
    "k != {D} and z != 's0'": [2, 3],
    "k == {D} or z == 's2'": [1, 2],
    "k not in [{D}] and z == 's2'": [2],
    "not (k == {D} or z == 's0')": [2, 3],
    "not (k >= {D} and z != 's3')": [0, 2, 3],
}


def _written(condition: str, form: str) -> str:
    day = "'2024-01-02 00:00:00+00:00'" if "zone" in form else "'2024-01-02'"
    return condition.replace("{D}", day)


def _frame(form: str) -> pd.DataFrame:
    return pd.DataFrame({"k": FORMS[form], "z": SECRETS})


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(("condition", "rows"), CONDITIONS.items())
def test_each_storage_form_gives_the_same_rows(condition: str, rows: list[int], form: str) -> None:
    mask = _eval_predicate(_frame(form), _written(condition, form), "redact", column="z")
    assert mask.dtype == bool
    assert [i for i, hit in enumerate(mask) if hit] == rows


@pytest.mark.parametrize("condition", CONDITIONS)
def test_the_answer_is_that_of_pandas_on_datetime64(condition: str) -> None:
    """The reference: pandas' own evaluator on a plain `datetime64` column."""
    frame = _frame("datetime64")
    known = frame.eval(_written(condition, "datetime64"), engine="numexpr")
    assert [i for i, hit in enumerate(known) if hit] == CONDITIONS[condition]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    "condition",
    ["k != {D}", "k not in [{D}]", "not (k >= {D})", "k >= {D}", "not (k == {D} or z == 's0')"],
)
def test_each_route_gives_the_same_rows(
    condition: str, form: str, route: str, tmp_path: Path
) -> None:
    """The file keeps the pandas types in its footer, so an Arrow-backed column comes back as one."""
    table = pa.Table.from_pandas(_frame(form), preserve_index=False)
    config = job(tmp_path, "parquet", table, _written(condition, form), edge=route == "sequential")
    assert masked_rows(config, route) == CONDITIONS[condition]
