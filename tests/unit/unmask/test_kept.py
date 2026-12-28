"""A column the run kept holds its source values, and the report says so under `kept`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import unmask_pipeline
from decoy_engine.unmask import UnmaskColumnReport
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.unmask._cases import A, B, C, Case, edge, fpe, other
from tests.unit.unmask._run import masked_and_unmasked, texts

PARENT_NOTE = "it may still hold its parent's masked value"
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}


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
