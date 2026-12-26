"""An engine namespace is refused on every path a namespace is written on, on every route."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

VALUES = ["alice", "bob"]
NAMES = {"vault": "vault", "marker": "x/computed:uuid"}
COMPILE_CODES = {
    "vault": "plan.namespace_reserved",
    "marker": "plan.computed_draw_namespace_reserved",
}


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
    column = {"name": "v", "strategy": "hash"}
    block = {namespace: {"declared_by": ["t.v"]}}
    return {"t": (pa.table({"v": VALUES}), [column])}, {"namespaces": block}


def _relationship(namespace: str) -> tuple[dict[str, Any], dict[str, Any]]:
    tables = {
        name: (pa.table({"v": VALUES}), [{"name": "v", "strategy": "hash"}]) for name in ("p", "c")
    }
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
# The compile sites that ask `config.engine_namespace`: switched off to reach the run check.
COMPILE_SITES = (
    "decoy_engine.relationships._namespace.engine_namespace",
    "decoy_engine.plan.checks._nested_rules.engine_namespace",
    "decoy_engine.plan.checks._computed_draw.engine_namespace",
)


@pytest.mark.xfail(strict=True, reason="no engine namespace is refused on every path yet")
@pytest.mark.parametrize("checks", ["on", "off"])
@pytest.mark.parametrize("route", list(ROUTE_KWARGS))
@pytest.mark.parametrize("name", list(NAMES))
@pytest.mark.parametrize("path", list(PATHS))
def test_an_engine_namespace_is_refused(
    path: str,
    name: str,
    route: str,
    checks: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tables, extra = PATHS[path](NAMES[name])
    if route == "out_of_core" and path.startswith("nested"):
        pytest.skip("nested does not run out of core")
    if checks == "off":
        for site in COMPILE_SITES:
            monkeypatch.setattr(site, lambda _value: False)
    with pytest.raises(Exception) as caught:
        run(tmp_path, tables, **ROUTE_KWARGS[route], **extra)
    error = caught.value
    expected = COMPILE_CODES[name] if checks == "on" else str(reasons.runtime.NAMESPACE_RESERVED)
    assert getattr(error, "code", None) == expected
    assert not any(value in str(error) for value in VALUES)
    assert not list(tmp_path.glob("*.out.parquet"))
