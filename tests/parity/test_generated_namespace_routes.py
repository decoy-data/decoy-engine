"""Only a namespace a config writes can be refused, on every route.

The engine builds namespaces of its own from table and column names. A name that happens to hold
the reserved text `/computed:` once it is inside such a namespace is not a binding the user wrote,
so the job runs, and every route delivers the same values.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons, run_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution._errors import ExecutionError
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

# Both spellings put `/computed:` into a namespace the engine builds as `<kind>/<name>`.
NAMES = ["computed:x", "k/computed:x"]
GROUPS = ["a", "a", "b", "b"]


def _group_key(name: str) -> tuple[pa.Table, list[dict[str, Any]]]:
    columns = [
        {"name": "g", "strategy": "passthrough"},
        {"name": name, "strategy": "group_key", "provider_config": {"group_by": "g"}},
    ]
    return pa.table({"g": GROUPS, name: ["", "", "", ""]}), columns


def _grouped_series(name: str) -> tuple[pa.Table, list[dict[str, Any]]]:
    config = {"group_by": "g", "order_by": "o", "mode": "monotonic", "base": 10}
    columns = [
        {"name": "g", "strategy": "passthrough"},
        {"name": "o", "strategy": "passthrough"},
        {"name": name, "strategy": "grouped_series", "provider_config": config},
    ]
    return pa.table({"g": GROUPS, "o": [1, 2, 1, 2], name: [1, 2, 3, 4]}), columns


def _windowed_date(name: str) -> tuple[pa.Table, list[dict[str, Any]]]:
    config = {"anchor": "start", "min_days": 1, "max_days": 30}
    days = ["2024-01-15", "2024-06-30", "2024-11-02", "2024-12-01"]
    columns = [
        {"name": "start", "strategy": "passthrough"},
        {"name": name, "strategy": "windowed_date", "provider_config": config},
    ]
    return pa.table({"start": days, name: days}), columns


JOBS = {
    "group_key": (_group_key, ("default", "full_frame", "sequential", "chunked")),
    "grouped_series": (_grouped_series, ("default", "full_frame", "sequential", "chunked")),
    "windowed_date": (_windowed_date, ("default", "full_frame")),
}


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize(
    ("job", "route"), [(job, route) for job, (_, routes) in JOBS.items() for route in routes]
)
def test_a_column_name_inside_a_built_namespace_is_not_refused(
    job: str, route: str, name: str, tmp_path: Path
) -> None:
    build = JOBS[job][0]
    tables = {"t": build(name)}
    (tmp_path / "base").mkdir()
    base = run(tmp_path / "base", tables, **ROUTE_KWARGS["full_frame"]).outputs["t"]
    out = run(tmp_path, tables, **ROUTE_KWARGS.get(route, {})).outputs["t"]
    assert out.column(name).to_pylist() == base.column(name).to_pylist()


@pytest.mark.parametrize("route", ["full_frame", "sequential", "chunked"])
def test_a_table_name_inside_a_composite_namespace_is_not_refused(
    route: str, tmp_path: Path
) -> None:
    member = {"strategy": "faker", "provider": "composite_city_state_zip", "dtype": "string"}
    table = pa.table({"city": ["a", "b"], "state": ["TX", "MA"], "zip": ["1", "2"]})
    names = ["city", "state", "zip"]
    columns = [{"name": n, "coherent_with": [m for m in names if m != n], **member} for n in names]
    out = run(tmp_path, {"computed:t": (table, columns)}, **ROUTE_KWARGS[route])
    assert out.outputs["computed:t"].num_rows == 2


def test_a_parent_key_name_inside_a_generated_edge_namespace_is_not_refused() -> None:
    key = "computed:id"
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {},
        "tables": [
            {
                "name": "p",
                "row_count": 3,
                "generate_columns": [{"name": key, "type": "sequence", "start": 1}],
            },
            {
                "name": "c",
                "row_count": 4,
                "generate_columns": [
                    {
                        "name": key,
                        "type": "reference",
                        "reference_table": "p",
                        "reference_column": key,
                    }
                ],
            },
        ],
        "targets": {t: {"type": "file", "format": "csv", "path": f"./{t}.csv"} for t in ("p", "c")},
        "relationships": [
            {
                "parent": {"table": "p", "columns": [key]},
                "children": [{"table": "c", "columns": [key]}],
                "orphan_policy": "preserve",
            }
        ],
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    out = run_pipeline(
        dump, sources={}, engine_version="generated-ns", key_provider=THROWAWAY_KEY_PROVIDER
    )
    assert out.outputs["c"].num_rows == 4


@pytest.mark.parametrize("written", ["vault", "x/computed:y"])
@pytest.mark.parametrize("route", ["default", "full_frame", "sequential", "chunked"])
def test_a_written_reserved_namespace_on_group_key_is_refused_at_run(
    route: str, written: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    table, columns = _group_key("k")
    columns[1]["namespace"] = written
    # The compile check is switched off, so the run check is what answers.
    monkeypatch.setattr(
        "decoy_engine.plan.checks._computed_draw.engine_namespace", lambda _name: False
    )
    with pytest.raises(ExecutionError) as caught:
        run(tmp_path, {"t": (table, columns)}, **ROUTE_KWARGS.get(route, {}))
    assert caught.value.code == str(reasons.runtime.NAMESPACE_RESERVED)
