"""GEO-KEEP G2: a column's provider binding is judged with the run's registry, at the entry.

A lone column on `composite_name_email` is no output of that composite under the default
registry, so it would keep its source value. A foreign-key child takes its value from the FK
dispatch before the composite handler runs, so the refusal must come before FK grouping, seed
building and route selection: at the public entry, which holds the caller's registry. The same
name rebound to a scalar backend is an ordinary scalar column, `truncate keep: head` included.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.providers_v2 import get_default_registry
from tests._refusal_text import assert_summary_only
from tests.acceptance._f06_support import run

ROUTES = ("full_frame", "sequential", "out_of_core")


def _files(tmp_path: Path, tables: dict[str, pa.Table]) -> tuple[dict[str, Any], dict[str, Any]]:
    sources, targets = {}, {}
    for name, table in tables.items():
        path = str(tmp_path / f"{name}.parquet")
        pq.write_table(table, path)
        sources[name] = {"type": "file", "format": "parquet", "path": path}
        targets[name] = {"type": "file", "format": "parquet", "path": path + ".out"}
    return sources, targets


def _fk_config(tmp_path: Path, keys: tuple[str, ...]) -> tuple[dict[str, Any], dict[str, Any]]:
    """`child.p0` is a lone `composite_name_email` column and the first part of an FK of `keys`.

    The second child row is an orphan, kept by `preserve`."""
    parent = pa.table({f"id{i}": pa.array(["1", "2"]) for i in range(len(keys))})
    child = pa.table(
        {
            "cid": pa.array(["a", "b"]),
            **{f"p{i}": pa.array(["1", "SECRET"]) for i in range(len(keys))},
        }
    )
    tables = {"parent": parent, "child": child}
    sources, targets = _files(tmp_path, tables)
    lone = {"name": "p0", "strategy": "faker", "provider": "composite_name_email"}
    rest = [{"name": f"p{i}", "strategy": "hash", "namespace": "ns"} for i in range(1, len(keys))]
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": [
            {
                "name": "parent",
                "columns": [
                    {"name": f"id{i}", "strategy": "hash", "namespace": "ns"}
                    for i in range(len(keys))
                ],
            },
            {"name": "child", "columns": [{"name": "cid"}, lone, *rest]},
        ],
        "targets": targets,
        "relationships": [
            {
                "parent": {"table": "parent", "columns": [f"id{i}" for i in range(len(keys))]},
                "children": [{"table": "child", "columns": [f"p{i}" for i in range(len(keys))]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
        "namespaces": {},
    }
    for table in cfg["tables"]:
        for column in table["columns"]:
            column.setdefault("strategy", "passthrough")
    return cfg, tables


@pytest.mark.parametrize("keys", [("k",), ("k", "j")], ids=["single", "multi"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_lone_composite_fk_child_is_refused_before_any_output(
    tmp_path: Path, route: str, keys: tuple[str, ...]
) -> None:
    cfg, tables = _fk_config(tmp_path, keys)
    with pytest.raises(ExecutionError) as info:
        run(cfg, tables, execution_mode=route, auto_chunk=False)
    assert_summary_only(info.value, reasons.runtime.COMPOSITE_OUTPUT_COLUMN_MISSING)
    assert not [t for t in cfg["targets"].values() if Path(t["path"]).exists()]


def _scalar_rebound_registry() -> Any:
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_name_email"}
    )
    return base.override("composite_name_email", base.get_adapter("person_first_name"), caps)


def test_a_rebound_scalar_truncate_keeps_its_head(tmp_path: Path) -> None:
    """Under a registry that binds `composite_name_email` to a scalar backend, `keep: head` is
    the truncate setting, not a composite keep list."""
    table = pa.table({"s": pa.array(["abcdef", "uvwxyz"])})
    sources, targets = _files(tmp_path, {"t": table})
    column = {
        "name": "s",
        "strategy": "truncate",
        "provider": "composite_name_email",
        "provider_config": {"length": 2, "keep": "head"},
    }
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": [{"name": "t", "columns": [column]}],
        "targets": targets,
        "relationships": [],
        "namespaces": {},
    }
    result = run(cfg, {"t": table}, registry=_scalar_rebound_registry(), auto_chunk=False)
    assert result.outputs["t"].column("s").to_pylist() == ["ab", "uv"]
