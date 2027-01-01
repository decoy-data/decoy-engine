"""Every orphan policy that lets a job finish reports how many orphan rows it saw.

`warn`, `preserve` and `remap` give one `orphan_fk` warning per relationship, with the count in
`orphan_rows`, on every route. `preserve` and `remap` say what happened to the key. Values are
made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._lazy_build import build_lazy_source
from tests.unit.execution import _subset_run_support as subset_sup
from tests.unit.execution.test_lazy_path_route_admission import (
    _ooc_eligible_config,
    _parent_child_tables,
)

V = "orphan-counts"
ORPHANS = ["x-orphan-1", "x-orphan-2", "x-orphan-3"]
NOTE = {
    "warn": None,
    "preserve": "these rows keep their original key values",
    "remap": "these rows got new key values from the parent column's rule",
}
ROUTES = ["auto", "full_frame", "sequential", "out_of_core"]


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(subset_sup.VAR, "ab" * 32)


def _tables(orphans: list[str]) -> tuple[pa.Table, pa.Table]:
    parent, child = _parent_child_tables()
    keys = child.column("parent_id").to_pylist()
    keys[: len(orphans)] = orphans
    index = child.schema.get_field_index("parent_id")
    return parent, child.set_column(index, "parent_id", pa.array(keys, type=pa.string()))


def _run(
    tmp_path: Path, policy: str, mode: str, orphans: list[str], **kwargs: Any
) -> tuple[Any, dict[str, pa.Table]]:
    tables = _tables(orphans)
    config = _ooc_eligible_config(tmp_path, "parquet", tables=tables)
    config["relationships"][0]["orphan_policy"] = policy
    sources = dict(zip(("parent", "child"), tables, strict=True))
    result = run_pipeline(config, sources=sources, engine_version=V, execution_mode=mode, **kwargs)
    return result, sources


def _orphan_warnings(result: Any) -> list[Any]:
    return [w for w in result.warnings if w.code == "orphan_fk"]


def _assert_reported(result: Any, policy: str, count: int) -> None:
    (warning,) = _orphan_warnings(result)
    assert warning.column == "parent_id"
    assert warning.detail["orphan_rows"] == count
    assert warning.detail["child_table"] == "child"
    assert warning.detail["parent_table"] == "parent"
    assert warning.detail.get("note") == NOTE[policy]


@pytest.mark.parametrize("mode", ROUTES)
@pytest.mark.parametrize("policy", sorted(NOTE))
def test_the_orphan_rows_are_counted(tmp_path: Path, policy: str, mode: str) -> None:
    result, _ = _run(tmp_path, policy, mode, ORPHANS)
    _assert_reported(result, policy, len(ORPHANS))
    keys = result.outputs["child"].column("parent_id").to_pylist()[: len(ORPHANS)]
    assert (keys == ORPHANS) is (policy != "remap")


@pytest.mark.parametrize("mode", ["sequential", "out_of_core"])
@pytest.mark.parametrize("policy", sorted(NOTE))
def test_the_orphan_rows_are_counted_when_the_job_streams_to_a_sink(
    tmp_path: Path, policy: str, mode: str
) -> None:
    sink = ParquetTransactionalSink(tmp_path / "sunk")
    result, _ = _run(tmp_path, policy, mode, ORPHANS, sink=sink)
    _assert_reported(result, policy, len(ORPHANS))


@pytest.mark.parametrize("mode", ROUTES)
@pytest.mark.parametrize("policy", sorted(NOTE))
def test_a_job_without_orphans_says_nothing(tmp_path: Path, policy: str, mode: str) -> None:
    result, _ = _run(tmp_path, policy, mode, [])
    assert _orphan_warnings(result) == []


# A reorder threshold of 1 sends the out-of-core route through its streaming driver.
@pytest.mark.parametrize(
    "mode,reorder_from", [("sequential", None), ("out_of_core", None), ("out_of_core", 1)]
)
@pytest.mark.parametrize("policy", sorted(NOTE))
def test_the_orphan_rows_are_counted_when_the_sources_are_read_in_parts(
    tmp_path: Path, policy: str, mode: str, reorder_from: int | None
) -> None:
    config = _ooc_eligible_config(tmp_path, "parquet", tables=_tables(ORPHANS))
    config["relationships"][0]["orphan_policy"] = policy
    lazy = {name: build_lazy_source(name, config["sources"][name]) for name in ("parent", "child")}
    result = run_pipeline(
        config,
        sources=lazy,
        engine_version=V,
        execution_mode=mode,
        sink=ParquetTransactionalSink(tmp_path / "sunk"),
        out_of_core_reorder_threshold_rows=reorder_from,
    )
    _assert_reported(result, policy, len(ORPHANS))
