"""`truncate` on a column of whole numbers with empty cells: the user's file, each route."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy_engine import (
    PlanCompileError,
    run_mask_chunked,
    run_mask_pipeline_chunked,
)
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.out_of_core import LazySource
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config, with_an_edge
from tests.native._chunked_entry_support import ENGINE_VERSION, TABLE, key_provider, make_config

ROUTES: dict[str, dict[str, Any]] = {
    **ROUTE_KWARGS,
    # The default route, which may run the native operator instead of the pandas handler.
    "default": {},
    "out_of_core_lazy": ROUTE_KWARGS["out_of_core"],
}
HEAD = {"length": 3}
TAIL = {"length": 4, "keep": "tail"}


def _read(folder: Path, fmt: str, values: list[Any], kind: pa.DataType) -> pa.Table:
    """The column as a file of `fmt` holds it; `row` keeps a CSV line with an empty cell."""
    table = pa.table({"row": [f"r{i}" for i in range(len(values))], "n": pa.array(values, kind)})
    path = folder / f"input.{fmt}"
    if fmt == "csv":
        pacsv.write_csv(table, path)
        read = pacsv.read_csv(path)
    else:
        pq.write_table(table, path)
        read = pq.read_table(path)
    assert pa.types.is_integer(read.schema.field("n").type)
    return read


def _run(folder: Path, table: pa.Table, column: dict[str, Any], route: str) -> list[Any]:
    kwargs = dict(ROUTES[route])
    columns = [{"name": "row", "strategy": "passthrough"}, {"name": "n", **column}]
    tables = {"t": (table, columns)}
    with_an_edge(tables, kwargs)
    relationships = kwargs.pop("relationships", None)
    extra = {"relationships": relationships} if relationships else {}
    config = PipelineConfig.model_validate(build_config(folder, tables, **extra)).model_dump()
    sources: dict[str, Any] = {name: held for name, (held, _) in tables.items()}
    if route == "out_of_core_lazy":
        sources = {name: LazySource(folder / f"{name}.parquet") for name in tables}
    result = run_pipeline(
        config,
        sources=sources,
        engine_version="truncate-whole-numbers",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **kwargs,
    )
    return list(result.outputs["t"]["n"].to_pylist())


def _named(name: str, column: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, **column}


def _truncate(config: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"strategy": "truncate", "provider_config": config, **extra}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("fmt", ["csv", "parquet"])
@pytest.mark.parametrize(
    ("config", "filled"), [(HEAD, ["606", "7"]), (TAIL, ["0601", "7"])], ids=["head", "tail"]
)
def test_the_empty_cell_stays_empty_and_the_others_do_not_change(
    fmt: str, route: str, config: dict[str, Any], filled: list[str], tmp_path: Path
) -> None:
    for name in ("with", "without"):
        (tmp_path / name).mkdir()
    with_empty = _read(tmp_path / "with", fmt, [60601, 7, None], pa.int64())
    without = _read(tmp_path / "without", fmt, [60601, 7], pa.int64())
    assert _run(tmp_path / "with", with_empty, _truncate(config), route) == [*filled, None]
    assert _run(tmp_path / "without", without, _truncate(config), route) == filled


@pytest.mark.parametrize("route", ROUTES)
def test_a_mask_character_pads_to_the_length_of_the_whole_number(
    route: str, tmp_path: Path
) -> None:
    table = _read(tmp_path, "parquet", [60601, 7, None], pa.int64())
    out = _run(tmp_path, table, _truncate({"length": 1, "mask_char": "*"}), route)
    assert out == ["6****", "7", None]


BIG = {
    "int64": (pa.int64(), [2**63 - 1, None, 2**53 + 1, -(2**63)]),
    "uint64": (pa.uint64(), [2**64 - 1, None, 2**53 + 1, 2**63 + 1]),
}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", BIG)
@pytest.mark.parametrize("keep", ["head", "tail"])
def test_large_whole_numbers_keep_every_digit(
    keep: str, kind: str, route: str, tmp_path: Path
) -> None:
    arrow, values = BIG[kind]
    table = _read(tmp_path, "parquet", values, arrow)
    out = _run(tmp_path, table, _truncate({"length": 30, "keep": keep}), route)
    assert out == [None if v is None else str(v) for v in values]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("count", [1, 5])
def test_a_column_with_only_empty_cells_stays_empty(count: int, route: str, tmp_path: Path) -> None:
    table = _read(tmp_path, "parquet", [None] * count, pa.int64())
    assert _run(tmp_path, table, _truncate(HEAD), route) == [None] * count


@pytest.mark.parametrize("route", ROUTES)
def test_empty_cells_first_do_not_change_the_later_ones(route: str, tmp_path: Path) -> None:
    table = _read(tmp_path, "parquet", [None, None, None, 60601, 7], pa.int64())
    assert _run(tmp_path, table, _truncate(HEAD), route) == [None, None, None, "606", "7"]


@pytest.mark.parametrize("route", ["full_frame", "default"])
def test_a_nested_child_reads_the_whole_number_beside_an_empty_one(
    route: str, tmp_path: Path
) -> None:
    documents = [json.dumps({"n": v}) for v in (60601, 7, None)]
    table = pa.table({"row": ["a", "b", "c"], "n": documents})
    column = {
        "strategy": "nested",
        "provider_config": {"target": "$.n", "strategy": "truncate", "strategy_config": HEAD},
    }
    out = _run(tmp_path, table, column, route)
    assert [json.loads(doc)["n"] for doc in out] == ["606", "7", None]


@pytest.mark.parametrize("route", ROUTES)
def test_categorical_still_refuses_the_column(route: str, tmp_path: Path) -> None:
    table = _read(tmp_path, "parquet", [60601, 7, None], pa.int64())
    column = {"strategy": "categorical", "provider_config": {"categories": ["a", "b"]}}
    with pytest.raises(Exception) as caught:
        _run(tmp_path, table, column, route)
    assert getattr(caught.value, "code", None) == "null_bearing_int_unsupported"


@pytest.mark.parametrize("route", ROUTES)
def test_a_when_gate_on_the_number_column_is_refused_in_words(route: str, tmp_path: Path) -> None:
    table = _read(tmp_path, "parquet", [60601, 7, None], pa.int64())
    with pytest.raises(Exception) as caught:
        _run(tmp_path, table, _truncate(HEAD, when="row != 'r1'"), route)
    assert getattr(caught.value, "code", None) == "when_string_output_on_numeric_unsupported"
    assert PlanCompileError is type(caught.value)


@pytest.mark.parametrize("entry", [run_mask_pipeline_chunked, run_mask_chunked])
def test_the_chunk_entries_give_one_text_column(entry: Any) -> None:
    """One chunk with no empty cell, one with some, one with nothing but empty cells."""
    values = [60601, 7, 7, None, None, None]
    chunks = [pa.table({"n": pa.array(values[i : i + 2], pa.int64())}) for i in (0, 2, 4)]
    config = make_config([{"name": "n", **_truncate(HEAD)}])
    extra = {"source_schema": chunks[0].schema} if entry is run_mask_pipeline_chunked else {}
    out = list(
        entry(
            config,
            iter(chunks),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            **extra,
        )
    )
    # The public oracle types each chunk on its own: a chunk of only empty cells is `null`
    # there (compatibility contract). The native entry holds one type.
    if entry is run_mask_chunked:
        assert {table.schema.field("n").type for table in out} == {pa.string()}
    joined = pa.concat_tables(out, promote_options="default")
    assert joined["n"].to_pylist() == ["606", "7", "7", None, None, None]


def _key_job(folder: Path, keys: list[Any], route: str) -> Any:
    """A whole-number key, truncated on the parent and the child of one edge."""
    parent = pa.table({"k": pa.array(keys, pa.int64())})
    child = pa.table({"k": pa.array(keys[::-1], pa.int64())})
    rule = _truncate(HEAD)
    tables = {"p": (parent, [{"name": "k", **rule}]), "c": (child, [{"name": "k", **rule}])}
    relationships = [
        {
            "parent": {"table": "p", "columns": ["k"]},
            "children": [{"table": "c", "columns": ["k"]}],
            "orphan_policy": "preserve",
            "namespace": "ids",
        }
    ]
    config = PipelineConfig.model_validate(
        build_config(folder, tables, relationships=relationships)
    ).model_dump()
    sources: dict[str, Any] = {"p": parent, "c": child}
    if route == "out_of_core_lazy":
        sources = {name: LazySource(folder / f"{name}.parquet") for name in sources}
    return run_pipeline(
        config,
        sources=sources,
        engine_version="truncate-whole-numbers",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **ROUTES[route],
    )


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_a_truncated_key_with_empty_cells_stays_joined(route: str, tmp_path: Path) -> None:
    result = _key_job(tmp_path, [60601, 7, None], route)
    assert result.outputs["p"]["k"].to_pylist() == ["606", "7", None]
    assert result.outputs["c"]["k"].to_pylist() == [None, "7", "606"]


@pytest.mark.parametrize("route", ["out_of_core", "out_of_core_lazy"])
@pytest.mark.parametrize("keys", [[60601, 7], [60601, 7, None]], ids=["full", "with_empty"])
def test_out_of_core_refuses_a_truncated_whole_number_key(
    keys: list[Any], route: str, tmp_path: Path
) -> None:
    """With or without empty cells: a refusal, never other digits."""
    with pytest.raises(Exception) as caught:
        _key_job(tmp_path, keys, route)
    assert getattr(caught.value, "code", None) == "out_of_core_fk_key_dtype_unsupported"


@pytest.mark.parametrize("kind", [pa.int64(), pa.float64()], ids=["int", "float"])
@pytest.mark.parametrize("empty", [True, False], ids=["with_empty", "full"])
@pytest.mark.parametrize("size", [4, 2], ids=["one_chunk", "two_chunks"])
def test_a_when_gate_on_a_number_column_is_refused_however_the_chunks_are_cut(
    size: int, empty: bool, kind: pa.DataType
) -> None:
    """Every gated row sits in the first chunk, so the second holds only ungated numbers."""
    last = None if empty else 7
    data = pa.table(
        {
            "n": pa.array([60601, last, 12345, last], kind),
            "tag": ["x", "x", "y", "y"],
        }
    )
    config = make_config(
        [
            _named("n", _truncate(HEAD, when="tag == 'x'")),
            {"name": "tag", "strategy": "passthrough"},
        ]
    )
    chunks = [data.slice(start, size) for start in range(0, 4, size)]
    # The call itself refuses, so no chunk is ever handed out.
    with pytest.raises(Exception) as caught:
        run_mask_pipeline_chunked(
            config,
            iter(chunks),
            table=TABLE,
            source_schema=data.schema,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    assert getattr(caught.value, "code", None) == "gated_string_output_on_numeric_unsupported"


@pytest.mark.parametrize("route", ["full_frame", "default"])
def test_the_largest_unsigned_number_beside_an_empty_one_in_a_document(
    route: str, tmp_path: Path
) -> None:
    documents = [json.dumps({"n": v}) for v in (2**64 - 1, None)]
    table = pa.table({"row": ["a", "b"], "n": documents})
    rule = {"length": 4, "keep": "tail"}
    column = {
        "strategy": "nested",
        "provider_config": {"target": "$.n", "strategy": "truncate", "strategy_config": rule},
    }
    out = _run(tmp_path, table, column, route)
    assert [json.loads(doc)["n"] for doc in out] == ["1615", None]
