"""KEY-ONE E3 review fixes: float and naive-timestamp sources, boolean foreign keys, and dotted
table or column names under the value-keyed `faker` default."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_one._digests import faker_column
from tests.acceptance.key_one._helpers import rows_by_id

PASS_ID = {"name": "id", "strategy": "passthrough"}


def test_float_source_runs_and_keys_by_value(tmp_path: Path) -> None:
    """A non-null float column failed with float_canonicalization_unsupported under the new default.
    It runs: equal floats agree (0.0 and -0.0 included), null stays null, row order is free."""
    data: dict[str, list[Any]] = {
        "id": ["1", "2", "3", "4", "5", "6", "7"],
        "score": [1.5, 2.25, 1.5, None, 0.0, -0.0, 1e300],
    }
    columns = [PASS_ID, faker_column("score", "person_first_name")]
    rows = rows_by_id(columns, tmp_path, data=data)
    assert rows["1"]["score"] == rows["3"]["score"]
    assert rows["5"]["score"] == rows["6"]["score"]
    assert rows["4"]["score"] is None
    assert len({rows[i]["score"] for i in ("1", "2", "5", "7")}) > 1
    reversed_data = {k: list(reversed(v)) for k, v in data.items()}
    assert rows == rows_by_id(columns, tmp_path, data=reversed_data)


def test_naive_timestamp_source_runs_and_keys_by_value(tmp_path: Path) -> None:
    """A timezone-naive timestamp column failed with timezone_naive_datetime. It runs and keys by
    its wall-clock value."""
    data: dict[str, list[Any]] = {
        "id": ["1", "2", "3", "4"],
        "seen": [datetime(2024, 1, 1, 10), datetime(2024, 1, 2), datetime(2024, 1, 1, 10), None],
    }
    columns = [PASS_ID, faker_column("seen", "person_first_name")]
    rows = rows_by_id(columns, tmp_path, data=data)
    assert rows["1"]["seen"] == rows["3"]["seen"]
    assert rows["4"]["seen"] is None
    assert rows["1"]["seen"] != rows["2"]["seen"]


def _key_column(name: str, mode: str) -> dict[str, Any]:
    """The keyed FK column: the default faker on the sequential route; `hash` out-of-core, whose
    parent-key surface admits only hash, redact, truncate and passthrough."""
    if mode == "out_of_core":
        return {"name": name, "strategy": "hash", "namespace": "k_ns"}
    return faker_column(name, "person_first_name")


def _fk_output(
    tmp_path: Path, parent: pa.Array, child: pa.Array, mode: str, *, policy: str = "remap"
) -> dict[str, Any]:
    """Run a default-faker parent key and a child FK under `orphan_policy`, on one route.

    Returns the child's FK output by row label. `mode` is `sequential` or `out_of_core`.
    """
    tmp_path.mkdir(parents=True, exist_ok=True)
    parent_table = pa.table({"k": parent})
    child_table = pa.table({"row": [f"r{i}" for i in range(len(child))], "k_ref": child})
    for name, table in (("parent", parent_table), ("child", child_table)):
        pq.write_table(table, tmp_path / f"{name}.parquet")
    source = {"type": "file", "format": "parquet"}
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {**source, "path": str(tmp_path / f"{n}.parquet")} for n in ("parent", "child")
        },
        "tables": [
            {"name": "parent", "columns": [_key_column("k", mode)]},
            {
                "name": "child",
                "columns": [
                    {"name": "row", "strategy": "passthrough"},
                    _key_column("k_ref", mode),
                ],
            },
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.out.parquet")}
            for n in ("parent", "child")
        },
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["k"]},
                "children": [{"table": "child", "columns": ["k_ref"]}],
                "orphan_policy": policy,
                "namespace": "k_ns",
            }
        ],
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    kwargs: dict[str, Any] = {}
    if mode == "out_of_core":
        published = tmp_path / "published"
        sources: dict[str, Any] = {
            n: LazySource(path=tmp_path / f"{n}.parquet") for n in ("parent", "child")
        }
        kwargs["sink"] = ParquetTransactionalSink(published)
    else:
        sources = {"parent": parent_table, "child": child_table}
    result = run_pipeline(
        dump,
        sources=sources,
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        execution_mode=mode,
        **kwargs,
    )
    child_out = (
        pq.read_table(published / "child.parquet")
        if mode == "out_of_core"
        else result.outputs["child"]
    )
    return {r["row"]: r["k_ref"] for r in child_out.to_pylist()}


ROUTES = ["sequential", "out_of_core"]


@pytest.mark.parametrize("mode", ROUTES)
def test_orphan_bool_fk_keeps_its_fake_when_the_parent_row_appears(
    tmp_path: Path, mode: str
) -> None:
    """A boolean orphan under a boolean parent reaches the parent's handler as a boolean on every
    route (out-of-core folded it to the integer 1), so it keeps its fake once the parent row
    exists."""
    child = pa.array([True, False])
    orphan = _fk_output(tmp_path / "a", pa.array([False]), child, mode)
    matched = _fk_output(tmp_path / "b", pa.array([True, False]), child, mode)
    assert orphan == matched
    assert orphan["r0"] != orphan["r1"]


@pytest.mark.parametrize("mode", ROUTES)
def test_orphan_bool_under_an_int_parent_keeps_the_int_fake(tmp_path: Path, mode: str) -> None:
    """Child `True` under an int parent holding `0`: the orphan is keyed as the integer 1, the key
    the parent row `1` gets once it appears (it was keyed as a boolean, a different fake)."""
    child = pa.array([True])
    orphan = _fk_output(tmp_path / "a", pa.array([0], type=pa.int64()), child, mode)
    matched = _fk_output(tmp_path / "b", pa.array([0, 1], type=pa.int64()), child, mode)
    assert orphan == matched


@pytest.mark.parametrize("mode", ["sequential"])
def test_orphan_float_fk_above_2_pow_53_keeps_its_fake(tmp_path: Path, mode: str) -> None:
    """A float key of 2**54 is an integer; the orphan and the parent row key alike. (`hash` refuses
    floats, so the out-of-core route has no float parent key; its domain rule is in the law test.)"""
    big = 2.0**54
    child = pa.array([big])
    orphan = _fk_output(tmp_path / "a", pa.array([1.0]), child, mode)
    matched = _fk_output(tmp_path / "b", pa.array([1.0, big]), child, mode)
    assert orphan == matched


@pytest.mark.parametrize("flip", [False, True])
def test_dotted_names_do_not_share_a_mapping(tmp_path: Path, flip: bool) -> None:
    """Table `sales.eu` + column `name` and table `sales` + column `eu.name` are two columns: they
    get two namespaces, so one source value gets two independent fakes."""
    pairs = [("sales.eu", "name"), ("sales", "eu.name")]
    if flip:
        pairs.reverse()
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {
            t: {"type": "file", "format": "csv", "has_header": True, "path": f"{t}.csv"}
            for t, _ in pairs
        },
        "tables": [
            {"name": t, "columns": [faker_column(c, "person_first_name")]} for t, c in pairs
        ],
        "targets": {t: {"type": "file", "format": "csv", "path": f"o-{t}.csv"} for t, _ in pairs},
    }
    dump = PipelineConfig.model_validate(config).model_dump()
    namespaces = {t["name"]: t["columns"][0]["namespace"] for t in dump["tables"]}
    assert len(set(namespaces.values())) == 2
    assert namespaces["sales.eu"] == "sales\\.eu.name"
    assert namespaces["sales"] == "sales.eu\\.name"
