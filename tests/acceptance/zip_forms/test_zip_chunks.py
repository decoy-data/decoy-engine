"""A ZIP rule that needs its own cell only gives the same cells and counts on every route."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import (
    ParquetTransactionalSink,
    check_chunked_compatibility,
    run_mask_chunked,
)
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.zip_codes import reads_own_cell_only
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config, run

SIMPLE = {"type": "zip", "cascade": ["zip3", "suppress"]}
TEXT = [
    "60601",
    None,
    "2134",
    "60601-1234",
    "",
    "02134",
    "03601",
    " 10001 ",
    "K1A 0B1",
    "606011234",
]
NUMBERS = [60601, None, 2134, 3601, 606011234, None, 7, 10001]


def _repeat(cells: list[Any], count: int = 41) -> list[Any]:
    """`count` cells, so that no chunk size of the tests divides the column."""
    return [cells[i % len(cells)] for i in range(count)]


COLUMNS: dict[str, pa.Array] = {
    "text": pa.array(_repeat(TEXT), pa.string()),
    "large_text": pa.array(_repeat(TEXT), pa.large_string()),
    "int64": pa.array(_repeat(NUMBERS), pa.int64()),
    "double": pa.array([None if v is None else float(v) for v in _repeat(NUMBERS)], pa.float64()),
    "decimal": pa.array(
        [None if v is None else Decimal(v) for v in _repeat(NUMBERS)], pa.decimal128(12, 0)
    ),
    # The first bad cell, the first null and the only small area each come late.
    "late": pa.array(["60601"] * 30 + ["12", None, "03601"], pa.string()),
    "clean": pa.array(["60601"] * 20, pa.string()),
}


def _table(cells: pa.Array) -> pa.Table:
    return pa.table({"id": [f"k{i}" for i in range(len(cells))], "zip": cells})


def _columns(config: dict[str, Any] | None = None, **extra: Any) -> list[dict[str, Any]]:
    rule = {"name": "zip", "strategy": "geo_generalize", "provider_config": config or SIMPLE}
    return [{"name": "id", "strategy": "hash", "namespace": "ids"}, {**rule, **extra}]


def _masked(folder: Path, cells: pa.Array, columns: list[dict[str, Any]], **kwargs: Any) -> Any:
    folder.mkdir(parents=True, exist_ok=True)
    return run(folder, {"t": (_table(cells), columns)}, **kwargs)


def _seen(result: Any) -> tuple[list[str], dict[str, dict[str, Any]]]:
    found = [w for w in result.warnings if w.column == "zip"]
    assert len({w.code for w in found}) == len(found), "one warning per code and column"
    return result.outputs["t"]["zip"].to_pylist(), {w.code: dict(w.detail) for w in found}


def _chunks(size: int | None) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"auto_chunk": True, "auto_chunk_threshold_rows": 1}
    return kwargs if size is None else {**kwargs, "chunk_size_rows": size}


@pytest.mark.parametrize("size", [1, 7, None])
@pytest.mark.parametrize("kind", COLUMNS)
def test_chunks_equal_one_frame(kind: str, size: int | None, tmp_path: Path) -> None:
    whole = _masked(tmp_path / "whole", COLUMNS[kind], _columns(), **ROUTE_KWARGS["full_frame"])
    parts = _masked(tmp_path / "parts", COLUMNS[kind], _columns(), **_chunks(size))
    block = parts.quality_metrics["auto_chunk"]
    assert block["mode"] == "chunked", block["reason"]
    assert _seen(parts) == _seen(whole)
    assert parts.outputs["t"].schema.field("zip").type == pa.string()


def test_the_counts_are_those_of_the_column(tmp_path: Path) -> None:
    """Counted by hand, so two routes that are wrong in the same way do not pass."""
    result = _masked(tmp_path, COLUMNS["late"], _columns(), **_chunks(7))
    assert _seen(result) == (
        ["606"] * 30 + ["", "", ""],
        {
            "geo_generalize_cascade": {"rows_generalized": 1, "rows_suppressed": 1},
            "geo_generalize_zip_unreadable": {"table": "t", "rows": 1},
        },
    )
    text = _masked(tmp_path / "text", COLUMNS["text"], _columns(), **_chunks(1))
    # 41 cells: `2134` and `K1A 0B1` stand 4 times each, `03601` 4 times.
    assert _seen(text)[1] == {
        "geo_generalize_cascade": {"rows_generalized": 4, "rows_suppressed": 4},
        "geo_generalize_zip_unreadable": {"table": "t", "rows": 8},
    }


@pytest.mark.parametrize("route", ["sequential", "out_of_core"])
@pytest.mark.parametrize("kind", COLUMNS)
def test_the_foreign_key_routes_equal_one_frame(kind: str, route: str, tmp_path: Path) -> None:
    whole = _masked(tmp_path / "whole", COLUMNS[kind], _columns(), **ROUTE_KWARGS["full_frame"])
    other = _masked(tmp_path / route, COLUMNS[kind], _columns(), **ROUTE_KWARGS[route])
    assert _seen(other) == _seen(whole)


@pytest.mark.parametrize("kind", ["text", "int64", "late"])
def test_a_streamed_output_adds_up_too(kind: str, tmp_path: Path) -> None:
    whole = _masked(tmp_path / "whole", COLUMNS[kind], _columns(), **ROUTE_KWARGS["full_frame"])
    out = tmp_path / "published"
    parts = _masked(
        tmp_path / "parts",
        COLUMNS[kind],
        _columns(),
        sink=ParquetTransactionalSink(out),
        **_chunks(7),
    )
    assert parts.quality_metrics["auto_chunk"]["mode"] == "chunked"
    (file,) = out.rglob("*.parquet")
    warnings = {w.code: dict(w.detail) for w in parts.warnings if w.column == "zip"}
    assert (pq.read_table(file)["zip"].to_pylist(), warnings) == _seen(whole)


@pytest.mark.parametrize(
    "columns",
    [
        _columns(when="id != 'k3'"),
        [
            {"name": "id", "strategy": "passthrough"},
            {
                "name": "zip",
                "strategy": "nested",
                "provider_config": {
                    "target": "$.z",
                    "strategy": "geo_generalize",
                    "strategy_config": SIMPLE,
                },
            },
        ],
    ],
    ids=["when", "nested"],
)
def test_a_gated_or_nested_rule_runs_in_one_frame(
    columns: list[dict[str, Any]], tmp_path: Path
) -> None:
    nested = columns[1]["strategy"] == "nested"
    cells = pa.array(['{"z": "60601"}', '{"z": "12"}'] * 5) if nested else COLUMNS["text"]
    whole = _masked(tmp_path / "whole", cells, columns, **ROUTE_KWARGS["full_frame"])
    asked = _masked(tmp_path / "asked", cells, columns, **_chunks(7))
    assert asked.quality_metrics["auto_chunk"]["mode"] != "chunked"
    assert _seen(asked) == _seen(whole)


RULES: list[tuple[dict[str, Any], bool]] = [
    (SIMPLE, True),
    ({**SIMPLE, "k_threshold": 20_000}, True),
    ({**SIMPLE, "k_threshold": 1}, True),
    ({"type": "zip", "cascade": ["suppress"]}, True),
    ({"type": "zip", "cascade": ["zip3", "suppress", "zip5"]}, True),
    ({**SIMPLE, "k_threshold": 20_001}, False),
    ({**SIMPLE, "k_threshold": "20000"}, False),
    ({**SIMPLE, "k_threshold": True}, False),
    ({**SIMPLE, "k_threshold": None}, False),
    ({"type": "zip", "cascade": ["zip3", "state", "suppress"]}, False),
    ({"type": "zip", "cascade": ["zip5", "zip3", "suppress"]}, False),
    ({"type": "zip", "cascade": ["zip3"]}, False),
    ({"type": "zip"}, False),
    ({"type": "lat_lng", "cascade": ["suppress"]}, False),
    ({"type": "lat_lng", "cascade": ["h3_resolution_7", "suppress"]}, False),
]


@pytest.mark.parametrize(("config", "own_cell"), RULES)
def test_which_rules_need_their_own_cell_only(config: dict[str, Any], own_cell: bool) -> None:
    assert reads_own_cell_only(config) is own_cell


@pytest.mark.parametrize("config", [c for c, own in RULES if not own and "cascade" in c])
def test_every_other_rule_keeps_the_refusal(config: dict[str, Any]) -> None:
    job = {"tables": [{"name": "t", "columns": _columns(config)}]}
    with pytest.raises(PlanCompileError) as caught:
        check_chunked_compatibility(job, table="t", registry=get_default_registry())
    assert caught.value.code == "strategy_not_chunk_safe"


def test_a_gated_rule_is_refused_by_the_chunked_entry() -> None:
    job = {"tables": [{"name": "t", "columns": _columns(when="id != 'k3'")}]}
    with pytest.raises(PlanCompileError) as caught:
        check_chunked_compatibility(job, table="t", registry=get_default_registry())
    assert caught.value.code == "strategy_not_chunk_safe"


def test_a_chunk_without_rows_has_the_type_of_the_others(tmp_path: Path) -> None:
    source = _table(COLUMNS["text"])
    config = PipelineConfig.model_validate(
        build_config(tmp_path, {"t": (source, _columns())})
    ).model_dump()
    chunks = [source.slice(0, 5), source.slice(5, 0), source.slice(5)]
    out = list(
        run_mask_chunked(
            config,
            chunks,
            table="t",
            engine_version="zip-chunks",
            key_provider=THROWAWAY_KEY_PROVIDER,
        )
    )
    assert [part.num_rows for part in out] == [5, 0, 36]
    assert {part.schema.field("zip").type for part in out} == {pa.string()}


def test_a_threshold_above_the_limit_reads_the_column(tmp_path: Path) -> None:
    """Why it is no own-cell rule: 20,001 rows keep the prefix and 20,000 lose it."""
    config = {**SIMPLE, "k_threshold": 20_001}
    for rows, expected in ((20_000, ""), (20_001, "606")):
        cells = pa.array(["60601"] * rows)
        result = _masked(
            tmp_path / str(rows), cells, _columns(config), **ROUTE_KWARGS["full_frame"]
        )
        assert set(result.outputs["t"]["zip"].to_pylist()) == {expected}


@pytest.mark.parametrize("storage", ["python", "pyarrow"])
@pytest.mark.parametrize("route", ["full_frame", "out_of_core"])
def test_a_zip_column_without_rows_is_text(route: str, storage: str, tmp_path: Path) -> None:
    columns = [{"name": "zip", "strategy": "geo_generalize", "provider_config": SIMPLE}]
    table = pa.table({"zip": pa.array([], pa.string())})
    with pd.option_context("mode.string_storage", storage):
        out = run(tmp_path, {"t": (table, columns)}, **ROUTE_KWARGS[route]).outputs["t"]["zip"]
    assert (out.type, len(out)) == (pa.string(), 0)
