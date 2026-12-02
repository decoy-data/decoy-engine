"""DATE-RANGE-SENTINEL S2: ``preserve_values`` with ``group_by`` through the public routes.

AT-G1 on full_frame, auto and sequential, AT-G2 as a compile-time acceptance and a runtime refusal.
Expected shifts come from a run with no ``preserve_values`` on the non-sentinel rows only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.reason_adapter import reason_from_exception
from tests.parity.date_range._routes import CODE, ISO, config, run_route

FAR = "9999-12-31"
DAYS = [
    FAR,
    "2020-01-10",
    "2021-05-01",
    "2020-03-10",
    FAR,
    "2022-07-04",
    "2020-06-30",
    "2021-09-09",
]
PIDS = ["a", "b", "a", "c", "b", "b", "a", "c"]
SENTINEL_ROWS = (0, 4)
GROUP_ROUTES = ("full_frame", "auto", "sequential")
PID = {"name": "pid", "strategy": "passthrough"}


def _table(days: list[str], pids: list[str]) -> pa.Table:
    return pa.table(
        {
            "d": pa.array(days, pa.string()),
            "ref": pa.array([f"r{i}" for i in range(len(days))]),
            "pid": pa.array(pids),
        }
    )


def _job(tmp_path: Path, table: pa.Table, route: str, **extra: Any) -> dict[str, Any]:
    pc = {"min_days": -30, "max_days": 30, "date_format": ISO, "group_by": "pid", **extra}
    cfg = config(
        tmp_path,
        table,
        strategy="date_shift",
        provider_config=pc,
        parent=route == "sequential",
        extra_columns=(PID,),
    )
    if route == "sequential":  # the parent/child layout drops extra columns
        child = next(t for t in cfg["tables"] if t["name"] == "t")
        child["columns"].append(dict(PID))
    return cfg


def _days(table: pa.Table) -> list[str]:
    return table.column("d").to_pylist()


@pytest.mark.parametrize("route", GROUP_ROUTES)
def test_at_g1_sentinels_stay_and_groups_shift_as_without_them(tmp_path: Path, route: str) -> None:
    table = _table(DAYS, PIDS)
    cfg = _job(tmp_path, table, route, preserve_values=[FAR])
    got = _days(run_route(route, cfg, table))
    assert [got[i] for i in SENTINEL_ROWS] == [FAR, FAR]

    keep = [i for i in range(len(DAYS)) if i not in SENTINEL_ROWS]
    rest = _table([DAYS[i] for i in keep], [PIDS[i] for i in keep])
    (tmp_path / "ref").mkdir()
    expected = _days(run_route("full_frame", _job(tmp_path / "ref", rest, "full_frame"), rest))
    assert [got[i] for i in keep] == expected
    assert [got[i] for i in keep] != [DAYS[i] for i in keep]


@pytest.mark.parametrize("route", GROUP_ROUTES)
def test_at_g2_an_undeclared_far_date_is_still_refused(tmp_path: Path, route: str) -> None:
    table = _table(DAYS, PIDS)
    cfg = _job(tmp_path, table, route, preserve_values=["0001-01-01"])
    with pytest.raises(Exception) as caught:
        run_route(route, cfg, table)
    record = reason_from_exception(caught.value)
    assert (record.namespace, record.code) == ("runtime", CODE)
