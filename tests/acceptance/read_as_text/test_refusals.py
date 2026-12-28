"""What `read_as_text` refuses, before any row is read and with no value in the text."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from decoy_engine import (
    PipelineValidationError,
    run_mask_chunked,
    run_mask_pipeline_chunked,
    scan_sources,
)
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.io import iter_parquet_chunks
from decoy_engine.io.bounded_reader import ChunkBudget
from decoy_engine.profile import (
    DeclarationRequest,
    LazySource,
    build_lazy_source,
    prepare_declared_sources,
    profile_source,
)
from decoy_engine.subset import SubsetSource
from decoy_engine.subset._inputs import as_input
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.read_as_text._job import ROUTES, validated, write

CODE = "source_file.read_as_text_unsupported"
MISSING = "source_file.declared_column_missing"
MARK = 700000123
UNSUPPORTED: dict[str, pa.Array] = {
    "float": pa.array([float(MARK)]),
    "scaled": pa.array([Decimal(MARK)], pa.decimal128(12, 2)),
    "bool": pa.array([True]),
    "date": pa.array([date(2026, 1, 2)]),
    "bytes": pa.array([str(MARK).encode()]),
    "list": pa.array([[MARK]]),
}


def _config(folder: Path, column: pa.Array, declare: list[str]) -> dict[str, Any]:
    path = folder / "t.parquet"
    pq.write_table(pa.table({"k": column, "n": range(len(column))}), path)
    source = {"type": "file", "format": "parquet", "path": str(path), "read_as_text": declare}
    columns = [{"name": name, "strategy": "passthrough"} for name in ("k", "n")]
    return validated(folder, {"t": source}, {"t": columns})


def _chunks(config: dict[str, Any], declare: list[str]) -> Any:
    budget = ChunkBudget(
        chunk_budget_bytes=1 << 20,
        max_row_bytes=1 << 10,
        max_chunk_rows=1,
        out_row_bound=64,
        read_rows=2,
    )
    path = config["sources"]["t"]["path"]
    return iter_parquet_chunks(path, budget, table="t", read_as_text=declare)


def _subset_input(config: dict[str, Any]) -> Any:
    source = config["sources"]["t"]
    declared = tuple(source["read_as_text"])
    return as_input("t", SubsetSource(source["path"], "parquet", read_as_text=declared))


READERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "validate": lambda c: prepare_declared_sources(DeclarationRequest.for_validate(c)),
    "profile": profile_source,
    "scan": lambda c: scan_sources(c["sources"]),
    "schema": lambda c: build_lazy_source("t", c["sources"]["t"]).schema,
    "batches": lambda c: list(build_lazy_source("t", c["sources"]["t"]).iter_batches(2)),
    "open": lambda c: build_lazy_source("t", c["sources"]["t"]).open_batches(2),
    "table": lambda c: build_lazy_source("t", c["sources"]["t"]).to_table(),
    "projected_table": lambda c: build_lazy_source("t", c["sources"]["t"]).to_table(["n"]),
    "chunks": lambda c: list(_chunks(c, c["sources"]["t"]["read_as_text"])),
    "subset_schema": lambda c: _subset_input(c).polars_schema,
    "subset_keys": lambda c: _subset_input(c).key_frame(["n"]),
    "subset_rows": lambda c: _subset_input(c).filtered_frame([0]),
}


def _refused(call: Callable[[], Any], code: str = CODE, column: str = "k") -> str:
    with pytest.raises(PipelineValidationError) as caught:
        call()
    assert caught.value.code == code
    text = str(caught.value)
    assert column in text and str(MARK) not in text
    return text


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("kind", UNSUPPORTED)
def test_a_type_that_is_not_a_whole_number_is_refused(
    kind: str, reader: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, UNSUPPORTED[kind], ["k"])
    assert "sources.t.read_as_text: wrong type" in _refused(lambda: READERS[reader](config))


@pytest.mark.parametrize("reader", READERS)
def test_a_name_that_the_file_does_not_have_is_refused(reader: str, tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK]), ["k", "typo_id"])
    _refused(lambda: READERS[reader](config), MISSING, "typo_id")


NUMBERS = pa.table({"k": pa.array([MARK, 7]), "n": [0, 1]})
TEXT = pa.table({"k": [str(MARK), "7"], "n": [0, 1]})
ONLY_EMPTY = pa.table({"k": pa.nulls(2), "n": [0, 1]})
CHUNKED = {"table": "t", "engine_version": "e", "key_provider": THROWAWAY_KEY_PROVIDER}


@pytest.mark.parametrize("route", ROUTES)
def test_a_table_that_the_caller_hands_over_holds_text(route: str, tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    kwargs = {"engine_version": "e", "key_provider": THROWAWAY_KEY_PROVIDER, **ROUTES[route]}
    _refused(lambda: run_pipeline(config, sources={"t": NUMBERS}, **kwargs))


@pytest.mark.parametrize("table", [TEXT, ONLY_EMPTY], ids=["text", "only_empty"])
def test_a_table_of_text_or_of_empty_cells_is_accepted(table: pa.Table, tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    out = run_pipeline(
        config, sources={"t": table}, engine_version="e", key_provider=THROWAWAY_KEY_PROVIDER
    )
    assert out.outputs["t"]["k"].to_pylist() == table["k"].to_pylist()


def test_a_loader_table_holds_text(tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    calls: list[str] = []

    def loader(name: str) -> pa.Table:
        calls.append(name)
        return NUMBERS

    _refused(
        lambda: run_pipeline(
            config,
            source_loader=loader,
            source_loader_schemas={"t": NUMBERS.schema},
            engine_version="e",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )
    assert calls == []


def test_a_captured_plan_refuses_the_schema_that_the_run_refuses(tmp_path: Path) -> None:
    calls: list[str] = []
    texts = [
        _refused(
            lambda call=call, extra=extra: call(
                _config(tmp_path, pa.array([MARK, 7]), ["k"]),
                source_loader=calls.append,
                source_loader_schemas={"t": NUMBERS.schema},
                engine_version="e",
                **extra,
            )
        )
        for call, extra in (
            (capture_physical_plan_inputs, {}),
            (run_pipeline, {"key_provider": THROWAWAY_KEY_PROVIDER}),
        )
    ]
    assert texts[0] == texts[1]
    assert calls == []


def test_a_repeated_field_name_is_refused_as_without_the_setting(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.Table.from_arrays([pa.array([1])] * 3, names=["k", "x", "x"]), path)
    texts = []
    for declared in ((), ("k",)):
        with pytest.raises(Exception, match="duplicate field names") as caught:
            LazySource(path, read_as_text=declared).to_table(["k"])
        texts.append((type(caught.value), str(caught.value)))
    assert texts[0] == texts[1]


@pytest.mark.parametrize("position", [0, 1])
def test_a_chunk_holds_text_in_each_position(position: int, tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    chunks = [TEXT, TEXT]
    chunks[position] = NUMBERS
    seen: list[pa.Table] = []
    _refused(lambda: seen.extend(run_mask_chunked(config, iter(chunks), **CHUNKED)))
    assert len(seen) <= position


def test_the_schema_of_a_chunk_stream_holds_text(tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    touched: list[int] = []

    def chunks() -> Any:
        touched.append(1)
        yield NUMBERS

    _refused(
        lambda: list(
            run_mask_pipeline_chunked(config, chunks(), source_schema=NUMBERS.schema, **CHUNKED)
        )
    )
    assert touched == []


def test_the_chunk_reader_takes_the_same_declaration(tmp_path: Path) -> None:
    config = _config(tmp_path, pa.array([MARK, 7]), ["k"])
    chunks = list(_chunks(config, ["k"]))
    out = pa.concat_tables(run_mask_chunked(config, iter(chunks), **CHUNKED))
    assert out["k"].to_pylist() == [str(MARK), "7"]


@pytest.mark.parametrize("fmt", ["csv", "fixed_width"])
def test_only_a_parquet_source_takes_the_setting(fmt: str) -> None:
    source: dict[str, Any] = {"type": "file", "format": fmt, "path": "x", "read_as_text": ["k"]}
    if fmt == "csv":
        source["has_header"] = True
    else:
        source["layout"] = {"columns": [{"name": "k", "start": 0, "width": 3}]}
    _setting_refused(source)


@pytest.mark.parametrize("kind", ["s3", "gcs"])
def test_a_cloud_csv_source_does_not_take_the_setting(kind: str) -> None:
    key = "key" if kind == "s3" else "object"
    _setting_refused(
        {"type": kind, "format": "csv", "bucket": "b", key: "x", "read_as_text": ["k"]}
    )


def _setting_refused(source: dict[str, Any]) -> None:
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {"t": source},
        "targets": {"t": {"type": "file", "format": "csv", "path": "o.csv"}},
        "tables": [{"name": "t", "columns": [{"name": "k", "strategy": "passthrough"}]}],
    }
    with pytest.raises(ValidationError, match="read_as_text is only valid when format='parquet'"):
        PipelineConfig.model_validate(config)


def test_a_text_column_stays_as_it_is(tmp_path: Path) -> None:
    source = write(tmp_path / "t.parquet", pa.table({"k": ["007", None, ""]}))
    source["read_as_text"] = ["k"]
    lazy = build_lazy_source("t", source)
    assert lazy is not None
    assert lazy.to_table()["k"].to_pylist() == ["007", None, ""]
