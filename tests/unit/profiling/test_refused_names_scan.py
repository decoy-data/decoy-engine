"""The scan and starter refusals name no table or column that the name policy refuses."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from decoy_engine.config import PipelineConfigError
from decoy_engine.profiling._starter_targets import allocate_targets, check_relationship_shapes
from decoy_engine.profiling.scan_set import scan_sources

PASSWORD = "made-up-pw-93"
# A secret in the query: the display policy refuses it, and the entry check lets it in.
URL = f"postgres://db.internal:5432/app?password={PASSWORD}"


def _source(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "a.csv"
    path.write_text("id,other\n1,2\n")
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def _relation(table: str, columns: list[str], child: str | None = None) -> dict[str, Any]:
    end = {"table": table, "columns": columns}
    kid = {"table": child or table, "columns": ["id"] * len(columns)}
    return {"parent": end, "children": [kid], "orphan_policy": "fail"}


def _refusal(*args: Any, **kwargs: Any) -> str:
    with pytest.raises(PipelineConfigError) as refused:
        scan_sources(*args, **kwargs)
    return str(refused.value)


@pytest.mark.parametrize(
    ("name", "shown"), [(URL, "<name>"), ("account.id", "'account.id'")], ids=["refused", "plain"]
)
def test_a_descriptor_refusal(name: str, shown: str) -> None:
    text = _refusal({name: {}})
    assert text == f"source descriptor for table {shown} is invalid"


@pytest.mark.parametrize(
    ("name", "shown"), [(URL, "<name>"), ("account.id", "'account.id'")], ids=["refused", "plain"]
)
def test_the_relationship_refusals(tmp_path: Path, name: str, shown: str) -> None:
    sources = {"t": _source(tmp_path), name: _source(tmp_path)}
    unknown = _refusal({"t": _source(tmp_path)}, relationships=[_relation(name, ["id"], "t")])
    assert unknown == f"relationship 1 names table {shown}, which is not in sources"
    repeated = _refusal(sources, relationships=[_relation(name, ["id", "id"])])
    assert repeated == f"relationship 1 repeats a key column of table {shown}"
    missing = _refusal(sources, relationships=[_relation(name, ["nope"])])
    assert missing == f"relationship 1 names a key column that table {shown} does not have"


@pytest.mark.parametrize(
    ("table", "column", "path"),
    [
        (URL, "id", "relationships[<name>].parent.<name>"),
        ("t", URL, "relationships[t].parent.t.<name>"),
        ("t", "nope", "relationships[t].parent.t.nope"),
    ],
    ids=["refused_table", "refused_column", "plain"],
)
def test_the_starter_refusal_of_a_relationship(table: str, column: str, path: str) -> None:
    fields = [SimpleNamespace(name="id")]
    scan = SimpleNamespace(
        tables=[SimpleNamespace(name="t", profile=SimpleNamespace(fields=fields))]
    )
    with pytest.raises(PipelineConfigError) as refused:
        check_relationship_shapes(scan, [_relation(table, [column])])
    (problem,) = refused.value.problems
    assert problem.location == "relationships[0]"
    assert problem.text == f"A declared relationship does not fit the scanned tables ({path})."


def test_the_starter_target_refusal() -> None:
    table = SimpleNamespace(name=URL, descriptor={"type": "gcs"})
    scan = SimpleNamespace(tables=[table])
    with pytest.raises(ValueError) as refused:
        allocate_targets(scan, {URL: {}})
    assert str(refused.value) == "the target given for table <name> is empty or not a mapping"
