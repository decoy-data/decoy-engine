"""An engine namespace is refused on every path a namespace is written on, on every route."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan._errors import PlanCompileError
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

VALUES = ["alice", "bob"]
NAMES = {"vault": "vault", "marker": "x/computed:uuid"}
COMPILE_CODES = {"vault": "namespace_reserved", "marker": "computed_draw_namespace_reserved"}
# A `hash` column must name its own namespace, so a bound one is tried with a `faker` column.
BOUND = {"name": "v", "strategy": "faker", "provider": "person_first_name"}


def _column(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    column = {"name": "v", "strategy": "hash", "namespace": namespace}
    return {"t": (pa.table({"v": VALUES}), [column])}, {}


def _nested(config: dict[str, Any], **more: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    column = {"name": "v", "strategy": "nested", "provider_config": config, **more}
    return {"t": (pa.table({"v": ['{"a":"alice"}', '{"a":"bob"}']}), [column])}, {}


def _nested_child(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    return _nested({"target": "$.a", "strategy": "hash", "namespace": namespace})


def _nested_rule(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    rule = {"target": "$.a", "strategy": "hash", "namespace": namespace}
    return _nested({"rules": [rule]}, namespace="own")


def _block_key(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    block = {namespace: {"declared_by": ["t.v"]}}
    return {"t": (pa.table({"v": VALUES}), [dict(BOUND)])}, {"namespaces": block}


def _relationship(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    tables = {name: (pa.table({"v": VALUES}), [dict(BOUND)]) for name in ("p", "c")}
    edge = {
        "parent": {"table": "p", "columns": ["v"]},
        "children": [{"table": "c", "columns": ["v"]}],
        "orphan_policy": "preserve",
        "namespace": namespace,
    }
    return tables, {"relationships": [edge]}


PATHS = {
    "column": _column,
    "nested child": _nested_child,
    "nested rule": _nested_rule,
    "namespaces block": _block_key,
    "relationship": _relationship,
}
# The compile site that asks `config.engine_namespace`: switched off to reach the run check.
COMPILE_SITES = ("decoy_engine.plan.checks._computed_draw.engine_namespace",)


def _reaches_the_check(path: str, route: str, checks: str) -> bool:
    """With the compile check off, only a run that reaches the column can refuse. `nested` does not
    run out of core, and neither does the `faker` parent key of the relationship case."""
    unreached = path.startswith("nested") or path == "relationship"
    return checks == "on" or route != "out_of_core" or not unreached


RUNS = [
    (path, name, route, checks)
    for path in PATHS
    for name in NAMES
    for route in ROUTE_KWARGS
    for checks in ("on", "off")
    if _reaches_the_check(path, route, checks)
]


@pytest.mark.parametrize(("path", "name", "route", "checks"), RUNS)
def test_an_engine_namespace_is_refused(
    path: str,
    name: str,
    route: str,
    checks: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tables, extra = PATHS[path](NAMES[name])
    if checks == "off":
        for site in COMPILE_SITES:
            monkeypatch.setattr(site, lambda _value: False)
    with pytest.raises(Exception) as caught:
        run(tmp_path, tables, **ROUTE_KWARGS[route], **extra)
    error = caught.value
    if checks == "on":
        assert isinstance(error, PlanCompileError)
        assert error.code == COMPILE_CODES[name]
    else:
        assert isinstance(error, ExecutionError)
        assert error.code == str(reasons.runtime.NAMESPACE_RESERVED)
    assert not any(value in str(error) for value in VALUES)
    assert not list(tmp_path.glob("*.out.parquet"))
