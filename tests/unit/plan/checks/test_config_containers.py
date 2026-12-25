"""The container rule: lists of mappings, refused by every entry before the config is read."""

from __future__ import annotations

from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import _pipeline_context, estimate_job, estimate_job_capacity
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.plan._compile import run_config_only_checks
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.checks import _provider_bindings
from decoy_engine.profile import Profile, TableProfile
from tests.native._chunked_entry_support import key_provider
from tests.unit.plan.conftest import _col

_CODE = "config_container_invalid"
_PARENT = pa.table({"id": pa.array(["a", "b", "c"])})
_CHILD = pa.table({"ref": pa.array(["a", "b", "a"])})
_SOURCES = {"p": _PARENT, "c": _CHILD}
_VERSION = "containers"


class _List(list[Any]):
    pass


class _Dict(dict[str, Any]):
    pass


def _config(tmp_path: Path, *, related: bool = True) -> dict[str, Any]:
    sources = {}
    for name, table in _SOURCES.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(table, path)
        sources[name] = {"type": "file", "format": "parquet", "path": str(path)}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "post_validation": False},
        "sources": sources,
        "targets": {
            n: {"type": "file", "format": "csv", "path": f"/dev/null.{n}"} for n in _SOURCES
        },
        "tables": [
            {"name": "p", "columns": [{"name": "id", "strategy": "hash", "namespace": "fk"}]},
            {"name": "c", "columns": [{"name": "ref", "strategy": "hash", "namespace": "fk"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["ref"]}],
                "orphan_policy": "preserve",
                "namespace": "fk",
            }
        ],
        "namespaces": {},
    }
    if not related:
        raw["relationships"] = []
    return PipelineConfig.model_validate(raw).model_dump()


def _profile() -> Profile:
    return Profile(
        schema_version=1,
        tables=tuple(
            TableProfile(
                name=name,
                row_count=3,
                columns=(_col(column, row_count=3, distinct_count=3),),
            )
            for name, column in (("p", "id"), ("c", "ref"))
        ),
        relationships=(),
        profiled_at=datetime(2026, 1, 1),
        decoy_engine_version="0.1.0",
    )


def _enter(entry: str, cfg: dict[str, Any], tmp_path: Path) -> Any:
    if entry == "config_only":
        return run_config_only_checks(cfg)
    if entry == "compile":
        return compile_plan(cfg, _profile(), decoy_engine_version="0.1.0", sources=NO_SOURCES)
    if entry == "capacity":
        return estimate_job_capacity(cfg, tmp_path)
    if entry in ("chunked", "pipeline_chunked"):
        kwargs: dict[str, Any] = {
            "table": "p",
            "engine_version": _VERSION,
            "key_provider": key_provider(),
        }
        if entry == "chunked":
            return list(run_mask_chunked(cfg, [_PARENT], **kwargs))
        return list(
            run_mask_pipeline_chunked(cfg, [_PARENT], source_schema=_PARENT.schema, **kwargs)
        )
    return run_pipeline(
        cfg,
        dict(_SOURCES),
        engine_version=_VERSION,
        execution_mode=entry,  # type: ignore[arg-type]
        key_provider=key_provider(),
    )


_ENTRIES = ("config_only", "compile", "auto", "chunked", "pipeline_chunked", "capacity")


def _rel(cfg: dict[str, Any]) -> dict[str, Any]:
    return cfg["relationships"][0]


# position -> (the mapping or list that holds it, the key or index)
_LIST_POSITIONS: dict[str, Any] = {
    "tables": lambda c: (c, "tables"),
    "tables[0].columns": lambda c: (c["tables"][0], "columns"),
    "tables[0].generate_columns": lambda c: (c["tables"][0], "generate_columns"),
    "tables[0].transforms": lambda c: (c["tables"][0], "transforms"),
    "relationships": lambda c: (c, "relationships"),
    "relationships[0].parent.columns": lambda c: (_rel(c)["parent"], "columns"),
    "relationships[0].children": lambda c: (_rel(c), "children"),
    "relationships[0].children[0].columns": lambda c: (_rel(c)["children"][0], "columns"),
}
_MAPPING_POSITIONS: dict[str, Any] = {
    "tables[0]": lambda c: (c["tables"], 0),
    "tables[0].columns[0]": lambda c: (c["tables"][0]["columns"], 0),
    "relationships[0]": lambda c: (c["relationships"], 0),
    "relationships[0].parent": lambda c: (_rel(c), "parent"),
    "relationships[0].children[0]": lambda c: (_rel(c)["children"], 0),
}
_NOT_A_LIST: dict[str, Any] = {
    "tuple": lambda v: tuple(v or ()),
    "mapping": lambda v: dict.fromkeys(("a",)),
    "iterator": lambda v: iter(list(v or ())),
    "string": lambda v: "x",
}
_NOT_A_MAPPING: dict[str, Any] = {
    "pairs": lambda v: list(v.items()),
    "tuple": lambda v: tuple(v.items()),
    "iterator": lambda v: iter(list(v.items())),
    "string": lambda v: "x",
}
_BAD = [
    *[
        (where, _LIST_POSITIONS[where], name, make)
        for where in _LIST_POSITIONS
        for name, make in _NOT_A_LIST.items()
    ],
    *[
        (where, _MAPPING_POSITIONS[where], name, make)
        for where in _MAPPING_POSITIONS
        for name, make in _NOT_A_MAPPING.items()
    ],
]


def _broken(tmp_path: Path, find: Any, make: Any) -> dict[str, Any]:
    cfg = _config(tmp_path)
    holder, key = find(cfg)
    current = holder[key] if isinstance(key, int) else holder.get(key)
    holder[key] = make(current)
    return cfg


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize(
    ("where", "find", "make"),
    [(w, f, m) for w, f, _, m in _BAD],
    ids=[f"{w}-{n}" for w, _, n, _ in _BAD],
)
def test_a_container_of_another_type_is_refused(
    tmp_path: Path, entry: str, where: str, find: Any, make: Any
) -> None:
    cfg = _broken(tmp_path, find, make)
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, tmp_path)
    assert exc.value.code == _CODE
    assert exc.value.path == where


@pytest.mark.parametrize(
    ("find", "make"), [(f, m) for _, f, _, m in _BAD], ids=[f"{w}-{n}" for w, _, n, _ in _BAD]
)
def test_estimate_job_returns_an_unpriceable_estimate(tmp_path: Path, find: Any, make: Any) -> None:
    estimate = estimate_job(_broken(tmp_path, find, make), tmp_path)
    assert (estimate.route, estimate.priceable) == ("unknown", False)
    assert estimate.notes == ("estimate unavailable (PlanCompileError)",)


def test_a_refusal_holds_no_config_value(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    cfg["tables"] = "MARKER-9137"
    with pytest.raises(PlanCompileError) as exc:
        run_config_only_checks(cfg)
    assert "9137" not in f"{exc.value} {exc.value.message} {exc.value.path}"


def _subclassed(node: Any, mapping: type) -> Any:
    if isinstance(node, dict):
        return mapping((k, _subclassed(v, mapping)) for k, v in node.items())
    if isinstance(node, list):
        return _List(_subclassed(v, mapping) for v in node)
    return node


_FORMS: dict[str, Any] = {
    "plain": lambda c: c,
    "dict and list subclasses": lambda c: _subclassed(c, _Dict),
    "OrderedDict": lambda c: _subclassed(c, OrderedDict),
    "model_dump": lambda c: PipelineConfig.model_validate(c).model_dump(),
}


@pytest.mark.parametrize("entry", _ENTRIES)
@pytest.mark.parametrize("form", list(_FORMS))
def test_each_accepted_form_compiles_and_runs(tmp_path: Path, form: str, entry: str) -> None:
    # The chunked entries mask one table of an unrelated pair.
    related = entry not in ("chunked", "pipeline_chunked")
    cfg = _FORMS[form](_config(tmp_path, related=related))
    _enter(entry, cfg, tmp_path)


def test_a_table_with_an_empty_column_list_compiles_and_runs() -> None:
    cfg = {"global_settings": {"seed": 42}, "tables": [{"name": "w", "columns": []}]}
    run_config_only_checks(cfg)
    assert list(run_mask_chunked(cfg, [], table="w", engine_version=_VERSION)) == []


@pytest.mark.parametrize(
    "entry",
    ["auto", "full_frame", "sequential", "out_of_core", "chunked", "pipeline_chunked"],
)
@pytest.mark.parametrize(
    "where",
    ["tables", "relationships[0].children", "relationships[0].parent.columns"],
)
def test_execution_refuses_without_the_compile_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str, where: str
) -> None:
    monkeypatch.setattr(_provider_bindings, "check_config_containers", lambda config: None)
    cfg = _broken(tmp_path, _LIST_POSITIONS[where], _NOT_A_LIST["tuple"])
    with pytest.raises(PlanCompileError) as exc:
        _enter(entry, cfg, tmp_path)
    assert exc.value.code == _CODE
    assert exc.value.path == where


def test_estimate_job_checks_the_containers_before_it_reads_the_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[object] = []
    monkeypatch.setattr(_pipeline_context, "classify_table_kinds", read.append)
    cfg = _broken(tmp_path, _LIST_POSITIONS["tables"], _NOT_A_LIST["tuple"])
    assert estimate_job(cfg, tmp_path).notes == ("estimate unavailable (PlanCompileError)",)
    assert read == []
