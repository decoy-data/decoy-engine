"""Validation without a file, validation with the footer of the file, and the run give a column of
`read_as_text` one type: text, or its `logical_type` when it has one."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PlanCompileError, run_config_only_checks
from decoy_engine.contracts.column_shape import build_source_facts
from tests.acceptance.read_as_text._job import ROUTES, run, validated, write

INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
    "error_policy": "fail",
}
# A strategy that writes its column without a read of it. The column is in the source all the same.
MADE = {"strategy": "derived", "provider_config": {"expression": 'concat(z, "x")'}}
WAYS = ["config only", "with the footer", "default", "full_frame", "sequential"]


def _config(folder: Path, surface: str, expression: str, declared: dict[str, Any]) -> Any:
    table = pa.table({"id": pa.array([7, 14, 700]), "z": ["a", "b", "c"]})
    source = write(folder / "t.parquet", table)
    assert source["read_as_text"] == ["id"]
    columns = [
        {"name": "id", "strategy": "passthrough", **declared},
        {"name": "z", "strategy": "passthrough"},
    ]
    if surface == "when":
        columns[1] = {"name": "z", "strategy": "redact", "when": expression}
    if surface == "derive":
        columns.append({"name": "made", "strategy": "passthrough"})
    # The sequential route takes only a job with a relationship, so every job has one beside `t`.
    key = pa.table({"x": ["1"]})
    rest = {name: write(folder / f"{name}.parquet", key) for name in ("parent", "child")}
    keep = [{"name": "x", "strategy": "passthrough"}]
    edge = {
        "parent": {"table": "parent", "columns": ["x"]},
        "children": [{"table": "child", "columns": ["x"]}],
        "orphan_policy": "preserve",
        "namespace": "edge",
    }
    tables = {"t": columns, "parent": keep, "child": keep}
    config = validated(folder, {"t": source, **rest}, tables, relationships=[edge])
    if surface == "filter":
        config["tables"][0]["transforms"] = [{"op": "filter", "expression": expression}]
    if surface == "derive":
        op = {"op": "derive", "column": "made", "expression": expression}
        config["tables"][0]["transforms"] = [op]
    return config


def _try(config: dict[str, Any], way: str) -> Any:
    """The output of a run, or None for a validation that accepts the config."""
    if way in ROUTES:
        return run(config, way).outputs["t"]
    path = config["sources"]["t"]["path"]
    facts = build_source_facts(caller={"t": pq.read_schema(path)})
    run_config_only_checks(config, **({"sources": facts} if way == "with the footer" else {}))
    return None


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("surface", ["when", "filter", "derive"])
@pytest.mark.parametrize(
    ("declared", "right", "wrong"),
    [
        ({}, "id == '7'", "id == 7"),
        ({}, "id in ['7', '9']", "id in [7, 9]"),
        (MADE, "id == '7'", "id == 7"),
        (INTEGER, "id == 7", "id == '7'"),
        (INTEGER, "id in [7, 9]", "id in ['7', '9']"),
    ],
    ids=["text", "text list", "a rule that makes its column", "declared", "declared list"],
)
def test_a_condition_has_one_answer(
    declared: dict[str, Any], right: str, wrong: str, surface: str, way: str, tmp_path: Path
) -> None:
    out = _try(_config(tmp_path, surface, right, declared), way)
    if out is not None and surface == "when":
        assert out["z"].to_pylist() == ["REDACTED", "b", "c"]
    elif out is not None and surface == "filter":
        assert out["z"].to_pylist() == ["a"]
    elif out is not None:
        assert out["made"].to_pylist() == [True, False, False]
    with pytest.raises(PlanCompileError) as caught:
        _try(_config(tmp_path, surface, wrong, declared), way)
    code = "when" if surface == "when" else "expression"
    assert caught.value.code == f"{code}_literal_type_mismatch"
    assert caught.value.reference == "id"


@pytest.mark.parametrize("way", WAYS[:2])
@pytest.mark.parametrize("surface", ["when", "filter", "derive"])
def test_a_column_that_is_not_listed_is_text_too(surface: str, way: str, tmp_path: Path) -> None:
    """`read_as_text` names it, so it is in the source."""
    config = _config(tmp_path, surface, "id == 7", {})
    del config["tables"][0]["columns"][0]
    with pytest.raises(PlanCompileError) as caught:
        _try(config, way)
    assert caught.value.reference == "id"


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("surface", ["filter", "derive"])
def test_text_joins_and_does_not_calculate(surface: str, way: str, tmp_path: Path) -> None:
    joined, calculated = ("id + z == '7a'", "id * 2 == 14")
    out = _try(_config(tmp_path, surface, joined, {}), way)
    if out is not None:
        name, want = ("z", ["a"]) if surface == "filter" else ("made", [True, False, False])
        assert out[name].to_pylist() == want
    with pytest.raises(PlanCompileError) as caught:
        _try(_config(tmp_path, surface, calculated, {}), way)
    assert caught.value.code == "expression_literal_type_mismatch"


@pytest.mark.parametrize("way", WAYS)
def test_a_strategy_that_needs_a_number_has_one_answer(way: str, tmp_path: Path) -> None:
    for declared, accepted in ((INTEGER, True), ({}, False)):
        config = _config(tmp_path, "when", "z == 'a'", declared)
        config["tables"][0]["columns"][0].update(
            strategy="top_code", provider_config={"preset": "hipaa_age"}
        )
        if accepted:
            _try(config, way)
            continue
        with pytest.raises(PlanCompileError) as caught:
            _try(config, way)
        assert caught.value.code == "column_shape_required"
