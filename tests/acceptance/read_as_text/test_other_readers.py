"""The scan, the relationship check, the subset command and the cloud readers keep the setting."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PipelineValidationError, scan_set_to_dict, scan_sources
from decoy_engine.config import PipelineConfig
from decoy_engine.profile import _cloud_readers as cr
from decoy_engine.profiling import starter_config
from decoy_engine.subset import run_subset, subset_inputs_from_config
from tests.acceptance.read_as_text._job import NEAR_FLOAT_EDGE, STORED, digits, write
from tests.unit.profile.test_cloud_to_frame_bounded import _desc, _serve

BIG = [NEAR_FLOAT_EDGE, None, -14, 7]


def _files(folder: Path) -> dict[str, Any]:
    """A numeric parent and a text child: the orders of one unknown customer, and one empty key."""
    parent = pa.table({"id": pa.array([NEAR_FLOAT_EDGE, -14, 7])})
    child = pa.table({"cust": [str(NEAR_FLOAT_EDGE), "-14", "8", None], "n": list("abcd")})
    return {
        "customers": write(folder / "customers.parquet", parent),
        "orders": write(folder / "orders.csv", child),
    }


RELATION = {
    "parent": {"table": "customers", "columns": ["id"]},
    "children": [{"table": "orders", "columns": ["cust"]}],
    "orphan_policy": "warn",
}


def test_the_relationship_check_of_a_scan_counts_real_orphans_only(tmp_path: Path) -> None:
    scan = scan_sources(_files(tmp_path), relationships=[RELATION])
    (facts,) = scan.relationships
    assert facts.status == "checked"
    assert (facts.children[0].orphan_rows, facts.children[0].null_key_rows) == (1, 1)


def test_a_scan_shows_text_and_the_starter_keeps_the_setting(tmp_path: Path) -> None:
    sources = _files(tmp_path)
    scan = scan_sources(sources)
    document = scan_set_to_dict(scan, detail=False)
    (customers,) = [t for t in document["tables"] if t["name"] == "customers"]
    assert customers["descriptor"]["read_as_text"] == ["id"]
    started = starter_config(scan).config
    assert started["sources"]["customers"]["read_as_text"] == ["id"]
    fields = {f.name: f for t in scan.tables for f in t.profile.fields}
    assert fields["id"].shape.name == "TEXT"


def test_a_subset_of_files_joins_and_writes_text(tmp_path: Path) -> None:
    config = {
        "sources": _files(tmp_path),
        "tables": [],
        "relationships": [{**RELATION, "orphan_policy": "preserve"}],
        "subset": {
            "seeds": [
                {"table": "customers", "mode": "keys", "key_columns": ["id"], "keys": [["-14"]]}
            ]
        },
    }
    orders = pa.table({"cust": [str(NEAR_FLOAT_EDGE), "-14", None], "n": list("abc")})
    config["sources"]["orders"] = write(tmp_path / "orders.parquet", orders)
    sources, relationships, seeds, policy = subset_inputs_from_config(config)
    run_subset(
        sources=sources,
        relationships=relationships,
        seeds=seeds,
        policy=policy,
        job_seed=b"0" * 32,
        engine_version="e",
        output_dir=tmp_path / "out",
    )
    assert pq.read_table(tmp_path / "out" / "customers.parquet").to_pydict() == {"id": ["-14"]}
    assert pq.read_table(tmp_path / "out" / "orders.parquet")["n"].to_pylist() == ["b"]


def test_a_local_copy_of_a_cloud_source_keeps_the_setting() -> None:
    remote = {"type": "s3", "bucket": "b", "key": "k", "format": "parquet", "read_as_text": ["id"]}
    config = {
        "sources": {"t": remote},
        "tables": [],
        "relationships": [],
        "subset": {
            "seeds": [{"table": "t", "mode": "keys", "key_columns": ["id"], "keys": [["1"]]}]
        },
    }
    sources, *_ = subset_inputs_from_config(config, local_copies={"t": "copy.parquet"})
    assert sources["t"].read_as_text == ("id",)


def _bytes(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    pq.write_table(table, sink)
    return sink.getvalue()


def _cloud(provider: str, declare: list[str]) -> Any:
    build = cr.build_s3_profile_source if provider == "s3" else cr.build_gcs_profile_source
    return build({**_desc(provider, "parquet"), "read_as_text": declare})


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("stored", STORED)
def test_a_cloud_file_gives_exact_text(
    stored: str, provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("botocore")
    table = pa.table({"k": STORED[stored], "n": range(len(STORED[stored]))})
    _serve(monkeypatch, provider, _bytes(table))
    source = _cloud(provider, ["k"])
    expected = digits(STORED[stored]).to_pylist()
    assert source.schema().field("k").type == pa.string()
    assert source.sample_table(10)["k"].to_pylist() == expected
    for frame in (source.sample_frame(10), source.to_frame()):
        assert [None if v is None or v != v else v for v in frame["k"]] == expected
        assert frame["n"].tolist() == list(range(len(expected)))


@pytest.mark.parametrize("provider", ["s3", "gcs"])
@pytest.mark.parametrize("read", ["schema", "sample_table", "sample_frame", "to_frame"])
def test_a_cloud_file_with_another_type_is_refused(
    read: str, provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("botocore")
    _serve(monkeypatch, provider, _bytes(pa.table({"k": [1.5]})))
    arguments = (5,) if read.startswith("sample") else ()
    with pytest.raises(PipelineValidationError) as caught:
        getattr(_cloud(provider, ["k"]), read)(*arguments)
    assert caught.value.code == "source_file.read_as_text_unsupported"


@pytest.mark.parametrize("kind", ["file", "s3", "gcs"])
def test_every_parquet_source_type_takes_the_setting(kind: str) -> None:
    place = {"file": {"path": "x"}, "s3": {"bucket": "b", "key": "x"}}
    where = place.get(kind, {"bucket": "b", "object": "x"})
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {"t": {"type": kind, "format": "parquet", **where, "read_as_text": ["k"]}},
        "targets": {"t": {"type": "file", "format": "csv", "path": "o.csv"}},
        "tables": [{"name": "t", "columns": [{"name": "k", "strategy": "passthrough"}]}],
    }
    dumped = PipelineConfig.model_validate(config).model_dump()
    assert dumped["sources"]["t"]["read_as_text"] == ["k"]
