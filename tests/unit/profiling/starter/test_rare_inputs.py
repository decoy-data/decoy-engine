"""Rare inputs of the starter config: each one compiles, runs and keeps its joins.

The sources are real files, read as `decoy run` reads them. All values are made up.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import read_fixed_width, write_fixed_width
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES, ColumnShape
from decoy_engine.detection.types import ModelRef
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from decoy_engine.profiling import detector_entry, scan_sources, starter_config
from decoy_engine.profiling._model_pass import ModelHit
from decoy_engine.profiling._starter_config import StarterConfig
from decoy_engine.profiling._starter_inference import infer_starter_strategy
from decoy_engine.profiling.scan_set import ScanSet

Sources = dict[str, dict[str, Any]]
REFS = [str(20001 + i) for i in range(100)]
LINKS = [f"https://example.com/item/{i}" for i in range(20)]
LEGACY = [f"LGC~{i * 7919 % 100000:05d}" for i in range(80)]


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_MASK_SECRET", "a1" * 32)


def _csv(root: Path, name: str, columns: dict[str, list[Any]]) -> dict[str, Any]:
    path = root / f"{name}.csv"
    pd.DataFrame(columns).to_csv(path, index=False)
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def _parquet(root: Path, name: str, column: str, values: pa.Array) -> dict[str, Any]:
    path = root / f"{name}.parquet"
    pq.write_table(pa.table({column: values}), path)
    return {"type": "file", "format": "parquet", "path": str(path)}


def _read(source: dict[str, Any]) -> pa.Table:
    if source["format"] == "parquet":
        return pq.read_table(source["path"])
    if source["format"] == "csv":
        frame = pd.read_csv(source["path"], dtype=str)
    else:
        frame = read_fixed_width(source["path"], source["layout"])
    return pa.Table.from_pandas(frame, preserve_index=False)


def _run(result: StarterConfig, sources: Sources) -> dict[str, pa.Table]:
    secret = {"mask_secret_ref": "env:DECOY_MASK_SECRET"}
    config = PipelineConfig.model_validate(
        {**result.config, "global_settings": secret}
    ).model_dump()
    compile_plan(
        config, profile_source(config, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    tables = {name: _read(source) for name, source in sources.items()}
    return dict(run_pipeline(config, sources=tables, engine_version="test").outputs)


def _entry(result: StarterConfig, table: str, column: str) -> dict[str, Any]:
    found = next(t for t in result.config["tables"] if t["name"] == table)
    return next(c for c in found["columns"] if c["name"] == column)


def _cells(out: dict[str, pa.Table], table: str, column: str) -> list[Any]:
    return out[table].column(column).to_pylist()


def test_a_name_recognised_by_values_in_one_table_joins_in_all(tmp_path: Path) -> None:
    sources = {
        "catalog": _csv(tmp_path, "catalog", {"resource": LINKS + LEGACY}),
        "orders": _csv(tmp_path, "orders", {"resource": LINKS * 3}),
    }
    result = starter_config(scan_sources(sources))
    for table in sources:
        assert _entry(result, table, "resource") == {
            "name": "resource",
            "strategy": "hash",
            "namespace": "resource",
        }
        assert "catalog.resource, orders.resource" in result.notes[(table, "resource")]
    out = _run(result, sources)
    catalog = _cells(out, "catalog", "resource")
    assert set(_cells(out, "orders", "resource")) <= set(catalog)
    assert not set(catalog) & set(LINKS + LEGACY)


@pytest.mark.parametrize("column", ["cust", "customer_id"])
def test_text_and_whole_number_copies_of_a_key_get_the_same_token(
    tmp_path: Path, column: str
) -> None:
    sources = {
        "a": _csv(tmp_path, "a", {column: REFS}),
        "b": _parquet(tmp_path, "b", column, pa.array([int(v) for v in REFS], pa.int64())),
    }
    result = starter_config(scan_sources(sources))
    assert _entry(result, "a", column)["logical_type"] == "integer"
    assert "logical_type" not in _entry(result, "b", column)
    assert "not a whole number" in result.notes[("a", column)]
    out = _run(result, sources)
    assert _cells(out, "a", column) == _cells(out, "b", column)
    assert not set(_cells(out, "a", column)) & set(REFS)


def test_text_that_is_not_a_plain_whole_number_is_not_declared(tmp_path: Path) -> None:
    sources = {
        "a": _csv(tmp_path, "a", {"cust": [f"0{v}" for v in REFS]}),
        "b": _parquet(tmp_path, "b", "cust", pa.array([int(v) for v in REFS], pa.int64())),
    }
    result = starter_config(scan_sources(sources))
    assert "logical_type" not in _entry(result, "a", "cust")
    _run(result, sources)


def test_a_fixed_width_target_holds_the_masked_values(tmp_path: Path) -> None:
    layout = {
        "columns": [
            {"name": "cust", "start": 0, "width": 5},
            {"name": "memo", "start": 5, "width": 6},
            {"name": "amt", "start": 11, "width": 9, "type": "int", "align": "right", "pad": "0"},
        ]
    }
    path = tmp_path / "t.fwf"
    frame = pd.DataFrame({"cust": REFS, "memo": ["hello"] * 100, "amt": range(1, 101)})
    write_fixed_width(frame, layout, path)
    sources = {"t": {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}}
    result = starter_config(scan_sources(sources))
    target = result.config["targets"]["t"]["layout"]
    source = result.config["sources"]["t"]["layout"]["columns"]
    assert [(c["start"], c["width"]) for c in source] == [(0, 5), (5, 6), (11, 9)]
    assert [c["start"] for c in target["columns"]] == [0, 64, 72]
    assert "64 characters wide" in result.notes[("t", "cust")]
    out = _run(result, sources)
    write_fixed_width(out["t"].to_pandas(), target, tmp_path / "out.fwf")
    masked = read_fixed_width(tmp_path / "out.fwf", target)
    assert masked["cust"].tolist() == _cells(out, "t", "cust")
    assert not set(masked["cust"]) & set(REFS)


@pytest.mark.parametrize("column", ["vault", "x/computed:y", "decoy-set-namespace-1"])
def test_a_reserved_column_name_gets_another_namespace(tmp_path: Path, column: str) -> None:
    sources = {
        "a": _csv(tmp_path, "a", {column: REFS}),
        "b": _csv(tmp_path, "b", {column: REFS}),
    }
    result = starter_config(scan_sources(sources))
    spaces = {_entry(result, t, column)["namespace"] for t in sources}
    assert len(spaces) == 1 and column not in spaces
    out = _run(result, sources)
    assert _cells(out, "a", column) == _cells(out, "b", column)
    reviewed = detector_entry("mrn", column)
    assert reviewed is not None and reviewed["namespace"] != column


def test_a_renamed_namespace_is_not_the_name_of_another_column(tmp_path: Path) -> None:
    sources = {"a": _csv(tmp_path, "a", {"vault": REFS, "key-vault": REFS})}
    result = starter_config(scan_sources(sources))
    assert _entry(result, "a", "vault")["namespace"] == "key-vault-2"
    _run(result, sources)


def _with_hit(scan: ScanSet, column: str, detector_id: str) -> ScanSet:
    hit = ModelHit("classifier", detector_id, ModelRef("m", "1"), "high", None)
    tables = tuple(dataclasses.replace(t, model_hits={column: (hit,)}) for t in scan.tables)
    return dataclasses.replace(scan, tables=tables)


@pytest.mark.parametrize("detector_id", ["icd10", "mrn", "npi", "iban"])
def test_a_model_hit_on_decimal_numbers_does_not_hash(tmp_path: Path, detector_id: str) -> None:
    values = pa.array([1.5 + i % 7 for i in range(100)])
    sources = {"t": _parquet(tmp_path, "t", "dx", values)}
    result = starter_config(_with_hit(scan_sources(sources), "dx", detector_id))
    assert _entry(result, "t", "dx") == {"name": "dx", "strategy": "redact"}
    assert "stored as decimal numbers" in result.notes[("t", "dx")]
    assert set(_cells(_run(result, sources), "t", "dx")) == {"REDACTED"}


def test_a_diagnosis_code_found_by_values_names_code_set(tmp_path: Path) -> None:
    codes = ["E11.9", "M79.3", "I10.0", "J45.9", "S72.001A"] * 40
    result = starter_config(scan_sources({"t": _csv(tmp_path, "t", {"col_a": codes})}))
    assert "code_set: icd10" in result.notes[("t", "col_a")]


def test_a_short_cell_in_a_zip_column_is_not_copied(tmp_path: Path) -> None:
    codes = [f"{10000 + 17 * i:05d}" for i in range(90)] + [str(300 + i) for i in range(10)]
    sources = {"t": _csv(tmp_path, "t", {"postal_code": codes})}
    out = _run(starter_config(scan_sources(sources)), sources)
    assert _cells(out, "t", "postal_code")[90:] == [""] * 10


def test_a_declared_whole_number_column_keeps_its_blanks(tmp_path: Path) -> None:
    sources = {
        "a": _csv(tmp_path, "a", {"cust": [*REFS, ""], "n": [1] * 101}),
        "b": _parquet(tmp_path, "b", "cust", pa.array([int(v) for v in REFS], pa.int64())),
    }
    out = _run(starter_config(scan_sources(sources)), sources)
    assert _cells(out, "a", "cust") == [*_cells(out, "b", "cust"), None]


@pytest.mark.parametrize("values_name", ["decimal", "no time zone"])
def test_a_confident_match_is_not_hashed_from_a_type_hash_cannot_read(values_name: str) -> None:
    shape = ColumnShape.FLOAT if values_name == "decimal" else ColumnShape.TIMESTAMP_NAIVE
    match = SimpleNamespace(detector_id="mrn", match_rate=1.0, confidence_bucket="high")
    stats = SimpleNamespace(name="mrn", detector_matches=[match], shape=shape)
    decision = infer_starter_strategy(stats)
    assert decision.strategy == "redact" and values_name in decision.review


APART = "equal ids do not get equal tokens"


def _copies(root: Path, ids: list[str]) -> Sources:
    whole = pa.array([20001 + i for i in range(3000)], pa.int64())
    return {
        "a": _csv(root, "a", {"cust": ids}),
        "b": _parquet(root, "b", "cust", whole),
    }


@pytest.mark.parametrize(("sample_rows", "advice"), [(500, "scan the whole file"), (None, "plain")])
def test_an_id_the_sample_did_not_reach_is_never_merged(
    tmp_path: Path, sample_rows: int | None, advice: str
) -> None:
    ids = [str(20001 + i) for i in range(2999)] + ["00020005"]
    sources = _copies(tmp_path, ids)
    result = starter_config(scan_sources(sources, sample_rows=sample_rows))
    assert result.shared_keys == ()
    for table in sources:
        assert "logical_type" not in _entry(result, table, "cust")
        note = result.notes[(table, "cust")]
        assert APART in note and advice in note and "a.cust is text and b.cust" in note
    cells = _cells(_run(result, sources), "a", "cust")
    assert cells[4] != cells[-1]


def test_a_sample_declares_nothing_and_a_whole_read_does(tmp_path: Path) -> None:
    sources = _copies(tmp_path, [str(20001 + i) for i in range(3000)])
    sampled = starter_config(scan_sources(sources, sample_rows=500))
    assert "logical_type" not in _entry(sampled, "a", "cust")
    assert APART in sampled.notes[("a", "cust")]
    whole = starter_config(scan_sources(sources, sample_rows=None))
    assert _entry(whole, "a", "cust")["logical_type"] == "integer"
    assert APART not in whole.notes[("a", "cust")]


@pytest.mark.parametrize(
    "cell", ["+20005", "-0", " 20005", "20005 ", "  20005  ", "1234567890123456789"]
)
def test_another_spelling_of_a_number_is_not_declared(tmp_path: Path, cell: str) -> None:
    sources = _copies(tmp_path, [str(20001 + i) for i in range(100)] + [cell])
    result = starter_config(scan_sources(sources))
    assert "logical_type" not in _entry(result, "a", "cust")
    assert APART in result.notes[("a", "cust")]
    _run(result, sources)


@pytest.mark.parametrize(("longest", "strategy"), [(64, "hash"), (65, "redact")])
def test_a_long_text_column_does_not_join_by_its_name_alone(
    tmp_path: Path, longest: int, strategy: str
) -> None:
    text = [f"Customer {i} asked for a refund".ljust(longest, ".") for i in range(100)]
    sources = {
        "a": _csv(tmp_path, "a", {"resource": text}),
        "b": _csv(tmp_path, "b", {"resource": LINKS * 5}),
    }
    result = starter_config(scan_sources(sources))
    assert _entry(result, "a", "resource")["strategy"] == strategy
    assert _entry(result, "b", "resource")["strategy"] == "hash"
    _run(result, sources)
