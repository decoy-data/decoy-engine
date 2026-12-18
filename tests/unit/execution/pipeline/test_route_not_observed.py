"""Sequential and streamed out-of-core runs say "not observed" for a column no lane observed.

Those two lanes publish dispositions only for the strategies with a native decision (hash, fpe,
categorical, and so on). An ordinary `redact` or a `windowed_date` column leaves no entry, so the
summary must say it did not observe a backend: no bare route that reads as one backend, and no
`native_applicable=False`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.execution.pipeline import route_summary
from tests._declared_schema import declare_rest
from tests._routing_overrides import override_routing
from tests.unit.execution import _r3_scenarios as sc
from tests.unit.execution.pipeline.test_route_plan import _run

PASS = {"strategy": "passthrough"}


def _job(
    tmp: Path, child_extra: dict[str, pa.Array] | None = None, **columns: list[dict[str, Any]]
):
    """The FK job with passthrough keys, so no key column leaves a disposition entry."""
    cfg, tables = sc.fk_job(tmp)
    for name, values in (child_extra or {}).items():
        tables["child"] = tables["child"].append_column(name, values)
    cfg["sources"]["child"]["path"] = sc._write(tmp, tables["child"], "child")
    cfg["tables"] = [
        {"name": "parent", "columns": columns["parent"]},
        {"name": "child", "columns": columns["child"]},
    ]
    declare_rest(cfg)
    return cfg, tables


def _summary(cfg: dict[str, Any], tables: Any, **kw: Any) -> Any:
    with override_routing(byte_estimate=False):
        result, _ = _run(cfg, tables, **kw)
    return route_summary(result.quality_metrics)


def test_a_sequential_windowed_date_column_is_not_observed(tmp_path: Path) -> None:
    days = pa.array([f"2020-01-{1 + i % 28:02d}" for i in range(sc.N)])
    cfg, tables = _job(
        tmp_path,
        child_extra={"start": days, "end": days},
        parent=[{"name": "id", **PASS}, {"name": "note", **PASS}],
        child=[
            {"name": "cid", **PASS},
            {"name": "parent_id", **PASS},
            {"name": "start", **PASS},
            {
                "name": "end",
                "strategy": "windowed_date",
                "provider_config": {"anchor": "start", "min_days": 1, "max_days": 30},
            },
        ],
    )
    summary = _summary(cfg, tables, out_of_core_threshold_rows=1_000)
    assert summary.route == "sequential"
    assert (summary.label, summary.native_applicable, summary.native_state) == (
        "sequential (not observed)",
        None,
        None,
    )
    assert summary.backend_mix == "not_observed"


def test_a_streamed_out_of_core_redact_column_is_not_observed(tmp_path: Path) -> None:
    cfg, tables = _job(
        tmp_path,
        parent=[{"name": "id", **PASS}, {"name": "note", "strategy": "redact"}],
        child=[{"name": "cid", **PASS}, {"name": "parent_id", **PASS}],
    )
    summary = _summary(cfg, tables, out_of_core_threshold_rows=10)
    assert summary.route == "out_of_core"
    assert (summary.label, summary.native_applicable, summary.native_state) == (
        "out_of_core (not observed)",
        None,
        None,
    )
