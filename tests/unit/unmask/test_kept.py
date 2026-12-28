"""A column the run kept holds its source values, and the report says so under `kept`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import unmask_pipeline
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transforms import TransformError
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.plan.column_access import run_can_rewrite
from decoy_engine.unmask import UnmaskColumnReport
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config
from tests.unit.unmask._cases import A, B, C, Case, edge, fpe, other
from tests.unit.unmask._run import masked_and_unmasked, texts

PARENT_NOTE = "it may still hold its parent's masked value"
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
SENTINEL = {"sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["2"]}}


def _reports(config: dict[str, Any], tables: dict[str, pa.Table]) -> dict[str, UnmaskColumnReport]:
    result = unmask_pipeline(config, tables, key_provider=THROWAWAY_KEY_PROVIDER)
    return {f"{r.table}.{r.column}": r for r in result.columns}


@pytest.mark.parametrize("route", ["full_frame", "out_of_core"])
def test_a_passthrough_column_is_kept(route: str, tmp_path: Path) -> None:
    source = pa.table({"x": [A, B], "note": ["n1", "n2"], "h": ["h1", "h2"]})
    columns = [fpe("x"), other("note", "passthrough"), other("h", "hash", namespace="ns")]
    _, _, result = masked_and_unmasked(tmp_path, Case({"t": (source, columns)}, {}), route)
    by_name = {r.column: r for r in result.columns if r.table == "t"}
    assert (by_name["note"].status, by_name["h"].status) == ("kept", "irreversible")
    assert by_name["note"].detail == "the run kept this column; it holds its source values"
    assert texts(result.outputs["t"], "note") == ["n1", "n2"]


def test_a_child_of_a_kept_parent_key_is_kept(tmp_path: Path) -> None:
    case = Case(
        {
            "p": (pa.table({"id": [A, B]}), [other("id", "passthrough")]),
            "c": (pa.table({"fk": [B, A]}), [other("fk", "from_parent")]),
        },
        {},
        [edge("p", ["id"], "c", ["fk"], "fail")],
    )
    _, _, result = masked_and_unmasked(tmp_path, case, "full_frame")
    assert [r.status for r in result.columns] == ["kept", "kept"]
    assert texts(result.outputs["c"], "fk") == [B, A]


@pytest.mark.parametrize(
    ("entry", "transforms"),
    [
        ({}, [{"op": "derive", "column": "note", "expression": "note"}]),
        ({**TEXT, "sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["-"]}}, []),
        ({**TEXT, "error_policy": "null"}, []),
    ],
)
def test_a_passthrough_column_the_run_can_change_is_not_kept(
    entry: dict[str, Any], transforms: list[dict[str, Any]]
) -> None:
    column = {**other("note", "passthrough"), **entry}
    table = {"name": "t", "columns": [column], "transforms": transforms}
    config = {"global_settings": {"seed": 7}, "tables": [table]}
    report = _reports(config, {"t": pa.table({"note": ["n"]})})["t.note"]
    assert report.status == "irreversible"


def test_an_op_whose_writes_cannot_be_named_counts_as_a_writer() -> None:
    """Config validation refuses such an op today, so the rule is asked for directly."""
    column = other("note", "passthrough")
    assert run_can_rewrite({"name": "t", "transforms": [{"op": "mystery"}]}, column)


def test_an_op_that_writes_no_cell_leaves_the_column_kept() -> None:
    table = {
        "name": "t",
        "columns": [other("note", "passthrough")],
        "transforms": [
            {"op": "sort", "by": ["note"]},
            {"op": "derive", "column": "z", "expression": "note"},
        ],
    }
    config = {"global_settings": {"seed": 7}, "tables": [table]}
    assert _reports(config, {"t": pa.table({"note": ["n"]})})["t.note"].status == "kept"


def _chain(root: str) -> dict[str, Any]:
    """p (listed) -> c (unlisted) -> g (passthrough) -> h (unlisted)."""
    keep = [other("fk", "passthrough")]
    return {
        "global_settings": {"seed": 7},
        "tables": [
            {"name": "p", "columns": [other("fk", root, namespace="ns")]},
            {"name": "c", "columns": []},
            {"name": "g", "columns": keep},
            {"name": "h", "columns": []},
        ],
        "relationships": [
            edge(parent, ["fk"], child, ["fk"], "fail")
            for parent, child in (("p", "c"), ("c", "g"), ("g", "h"))
        ],
    }


@pytest.mark.parametrize(("root", "may_hold"), [("hash", True), ("passthrough", False)])
def test_the_note_passes_a_listed_key_between_unlisted_ones(root: str, may_hold: bool) -> None:
    tables = {name: pa.table({"fk": [A, C]}) for name in ("c", "g", "h")}
    reports = _reports(_chain(root), tables)
    assert [reports[f"{t}.fk"].status for t in ("c", "h")] == ["untouched", "untouched"]
    assert reports["g.fk"].status == ("irreversible" if may_hold else "kept")
    for name in ("c.fk", "g.fk", "h.fk"):
        assert (PARENT_NOTE in reports[name].detail.lower()) is may_hold, reports[name]


ROUTES_WITH_TRANSFORMS = ["full_frame", "sequential", "chunked"]


def _keys() -> pa.Table:
    return pa.table({"id": pa.array([1, 2, 3], pa.int64())})


def _family(folder: Path, parent: pa.Table, column: dict[str, Any]) -> dict[str, Any]:
    """p (`column`) -> c (passthrough) -> g (passthrough)."""
    tables = {
        "p": (
            parent,
            [column, *([other("alt", "passthrough")] if "alt" in parent.schema.names else [])],
        ),
        "c": (_keys(), [other("id", "passthrough")]),
        "g": (_keys(), [other("id", "passthrough")]),
    }
    edges = [edge(a, ["id"], b, ["id"], "preserve") for a, b in (("p", "c"), ("c", "g"))]
    return build_config(folder, tables, relationships=edges)


@pytest.mark.parametrize("route", ROUTES_WITH_TRANSFORMS)
def test_a_key_a_transform_made_leaves_its_children_with_their_source(
    route: str, tmp_path: Path
) -> None:
    """A transform can only make a key the source lacks. The children keep their own values."""
    parent = pa.table({"alt": pa.array([3, 1, 2], pa.int64())})
    config = _family(tmp_path, parent, other("id", "passthrough"))
    config["tables"][0]["transforms"] = [{"op": "derive", "column": "id", "expression": "alt * 10"}]
    config = PipelineConfig.model_validate(config).model_dump()
    outputs = run_pipeline(
        config,
        sources={"p": parent, "c": _keys(), "g": _keys()},
        engine_version="u",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **dict(ROUTE_KWARGS[route]),
    ).outputs
    assert outputs["p"]["id"].to_pylist() == [30, 10, 20]
    assert outputs["c"]["id"].to_pylist() == outputs["g"]["id"].to_pylist() == [1, 2, 3]
    reports = _reports(config, dict(outputs))
    assert [reports[f"{t}.id"].status for t in "pcg"] == ["irreversible", "kept", "kept"]


def test_a_run_cannot_rewrite_a_key_the_source_holds(tmp_path: Path) -> None:
    config = _family(tmp_path, _keys(), other("id", "passthrough"))
    config["tables"][0]["transforms"] = [{"op": "derive", "column": "id", "expression": "id * 10"}]
    with pytest.raises(TransformError) as caught:
        run_pipeline(
            PipelineConfig.model_validate(config).model_dump(),
            sources={name: _keys() for name in "pcg"},
            engine_version="u",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    assert caught.value.code == "derive_column_already_exists"


@pytest.mark.parametrize("strategy", ["passthrough", "from_parent"])
@pytest.mark.parametrize("policy", [{"error_policy": "null"}, SENTINEL])
def test_a_run_refuses_a_declared_cast_on_a_kept_parent_key(
    strategy: str, policy: dict[str, Any], tmp_path: Path
) -> None:
    text = pa.table({"id": ["1", "2", "3"]})
    declared = {**other("id", strategy), **TEXT, **policy}
    keep = other("id", "passthrough")
    top = declared if strategy == "passthrough" else keep
    middle = keep if strategy == "passthrough" else declared
    tables = {"a": (text, [top]), "p": (text, [middle])}
    edges = [edge("a", ["id"], "p", ["id"], "preserve")]
    config = build_config(tmp_path, tables, relationships=edges)
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(
            PipelineConfig.model_validate(config).model_dump(),
            sources={"a": text, "p": text},
            engine_version="u",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    assert caught.value.code == "declared_type_strategy_incompatible"


def test_a_declared_cast_that_nulls_a_passthrough_value_leaves_it_not_kept(tmp_path: Path) -> None:
    """Off a key, the run accepts the cast, so the column no longer holds every source value."""
    text = pa.table({"id": ["1", "2", "3"]})
    column = {**other("id", "passthrough"), **TEXT, **SENTINEL}
    config = PipelineConfig.model_validate(
        build_config(tmp_path, {"a": (text, [column])})
    ).model_dump()
    outputs = run_pipeline(
        config, sources={"a": text}, engine_version="u", key_provider=THROWAWAY_KEY_PROVIDER
    ).outputs
    assert outputs["a"]["id"].to_pylist() == ["1", None, "3"]
    assert _reports(config, dict(outputs))["a.id"].status == "irreversible"
