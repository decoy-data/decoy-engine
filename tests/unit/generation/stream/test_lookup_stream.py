"""GEN-STREAM-ALL S2a: a `lookup` column streams, and its bytes equal the resident draw.

The oracle is the whole-table generator (`_generate_tables_from_config`), which still draws a
lookup column through `lookup_column_values`. Each case also asserts the core took the streamed
path, so a column that fell back to the whole-table route cannot pass by comparing it to itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _plan_entry
from decoy_engine.generation._streamed import GenerationResult, run_generation
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import plan_of

ROWS = 300
_BATCHES = (1, 7, 4096)


def _csv(tmp_path: Path, text: str) -> str:
    path = tmp_path / "list.csv"
    path.write_bytes(text.encode("utf-8"))
    return str(path)


def _parquet(tmp_path: Path) -> str:
    path = tmp_path / "list.parquet"
    pq.write_table(pa.table({"v": [10, 20, 30, 40], "w": [1.0, 2.0, 3.0, 4.0]}), path)
    return str(path)


def _cases(tmp_path: Path) -> dict[str, dict[str, Any]]:
    csv = _csv(tmp_path, "v,w\nred,5\ngreen,3\nblue,2\n")
    return {
        "csv": {"file": csv},
        "csv_weighted": {"file": csv, "weight_column": "w"},
        "parquet_int_weighted": {"file": _parquet(tmp_path), "weight_column": "w"},
        "codeset": {"codeset": "hcpcs"},
    }


CASE_NAMES = ("csv", "csv_weighted", "parquet_int_weighted", "codeset")


def _plan_parts(col: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    config = fx.config([fx.table("t", ROWS, [{"name": "x", "type": "lookup", **col}])])
    prepared = _plan_entry._prepare(plan_of(config), "test")
    return prepared.config, prepared.run_kwargs()


def _streamed(
    config: dict[str, Any], kwargs: dict[str, Any], batch: int, **run: Any
) -> GenerationResult:
    return run_generation(config, batch_rows=batch, legacy_kwargs=kwargs, **run)


@pytest.mark.parametrize("null_probability", [None, 0.3])
@pytest.mark.parametrize("case", CASE_NAMES)
def test_streamed_values_equal_the_resident_draw(
    tmp_path: Path, case: str, null_probability: float | None
) -> None:
    col = dict(_cases(tmp_path)[case])
    if null_probability is not None:
        col["null_probability"] = null_probability
    config, kwargs = _plan_parts(col)
    legacy = _generate_tables_from_config(config, **kwargs)["t"]
    assert len(set(legacy.column("x").to_pylist())) > 1
    for batch in _BATCHES:
        result = _streamed(config, kwargs, batch)
        assert result.reason == "no_sink"
        assert result.tables is not None
        got = result.tables["t"]
        assert got.column("x").to_pylist() == legacy.column("x").to_pylist()
        assert got.schema.field("x").type == legacy.schema.field("x").type


def test_an_uneven_partition_gives_the_same_values(tmp_path: Path) -> None:
    config, kwargs = _plan_parts({**_cases(tmp_path)["csv_weighted"], "null_probability": 0.3})
    whole = _streamed(config, kwargs, ROWS).tables
    parts = run_generation(
        config, legacy_kwargs=kwargs, partition=lambda _t, n: [1, 6, n - 7]
    ).tables
    assert whole is not None and parts is not None
    assert parts["t"].column("x").to_pylist() == whole["t"].column("x").to_pylist()


def test_a_lookup_only_plan_streams_to_a_bounded_sink(tmp_path: Path) -> None:
    config, kwargs = _plan_parts(_cases(tmp_path)["csv_weighted"])
    result = _streamed(config, kwargs, 64, sink=ParquetTransactionalSink(tmp_path / "out"))
    assert result.mode == "streamed" and result.reason == "eligible"
    assert result.tables is None and result.declines == ()
    written = pq.read_table(tmp_path / "out" / "t.parquet").column("x").to_pylist()
    legacy = _generate_tables_from_config(config, **kwargs)["t"].column("x").to_pylist()
    assert written == legacy


def test_a_lookup_beside_other_streamed_columns_stays_streamed(tmp_path: Path) -> None:
    cols = [
        {"name": "id", "type": "sequence", "start": 1},
        {"name": "x", "type": "lookup", **_cases(tmp_path)["csv"]},
        {"name": "c", "type": "categorical", "categories": ["a", "b"]},
    ]
    config = fx.config([fx.table("t", ROWS, cols)])
    prepared = _plan_entry._prepare(plan_of(config), "test")
    result = _streamed(prepared.config, prepared.run_kwargs(), 50)
    assert result.reason == "no_sink" and result.declines == ()


def test_a_missing_pinned_list_raises_as_the_resident_draw_does(tmp_path: Path) -> None:
    config, kwargs = _plan_parts(_cases(tmp_path)["csv"])
    kwargs = {k: v for k, v in kwargs.items() if k != "lookup_lists"}
    with pytest.raises(ValueError, match="no pinned lookup list"):
        _streamed(config, kwargs, 50)


def test_a_byte_budget_still_refuses_a_lookup_column(tmp_path: Path) -> None:
    from decoy_engine import reasons
    from decoy_engine.generation._streamed import GenerationUnboundedError

    config, kwargs = _plan_parts(_cases(tmp_path)["csv"])
    with pytest.raises(GenerationUnboundedError) as exc:
        _streamed(config, kwargs, 64, budget_bytes=256 * 1024 * 1024)
    assert exc.value.code == reasons.runtime.GENERATION_COLUMN_UNBOUNDED


# Round 1: a lookup column is admitted only when its streamed output provably equals the
# resident output (the resident Arrow type comes from the emitted rows).


def _parquet_list(tmp_path: Path, values: list[Any], type_: pa.DataType | None = None) -> str:
    path = tmp_path / "typed.parquet"
    pq.write_table(pa.table({"v": pa.array(values, type=type_)}), path)
    return str(path)


def _equal_to_legacy(config: dict[str, Any], kwargs: dict[str, Any]) -> GenerationResult:
    legacy = _generate_tables_from_config(config, **kwargs)["t"]
    result = _streamed(config, kwargs, 7)
    assert result.tables is not None
    got = result.tables["t"]
    # repr, because NaN does not equal itself
    assert repr(got.column("x").to_pylist()) == repr(legacy.column("x").to_pylist())
    assert got.schema.field("x").type == legacy.schema.field("x").type
    return result


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ([1, None, 3], "lookup_null_entry"),
        (["a", None], "lookup_null_entry"),
        ([1.0, float("nan")], "lookup_nan_entry"),
    ],
)
def test_a_list_that_changes_the_resident_output_is_declined(
    tmp_path: Path, values: list[Any], reason: str
) -> None:
    col = {"file": _parquet_list(tmp_path, values), "null_probability": 0.3}
    config, kwargs = _plan_parts(col)
    result = _equal_to_legacy(config, kwargs)
    assert result.reason == f"legacy:gen_legacy_{reason}"


def test_an_integer_list_beyond_int64_is_declined(tmp_path: Path) -> None:
    from decoy_engine.generation._admission import classify_plan

    config, kwargs = _plan_parts({"file": _parquet_list(tmp_path, [1, 2**63], pa.uint64())})
    column = classify_plan(config, lookup_lists=kwargs["lookup_lists"]).columns[0]
    assert (column.eligible, column.reason) == (False, "lookup_value_type")


def test_a_nan_list_keeps_the_resident_child_keys(tmp_path: Path) -> None:
    list_path = _parquet_list(tmp_path, [float("nan"), 1.0, 2.0])
    cols = [{"name": "x", "type": "lookup", "file": list_path}]
    child = [
        {
            "name": "r",
            "type": "reference",
            "reference_table": "t",
            "reference_column": "x",
        }
    ]
    config = fx.config([fx.table("t", ROWS, cols), fx.table("c", ROWS, child)])
    prepared = _plan_entry._prepare(plan_of(config), "test")
    cfg, kwargs = prepared.config, prepared.run_kwargs()
    legacy = _generate_tables_from_config(cfg, **kwargs)
    result = _streamed(cfg, kwargs, 7)
    assert result.reason.startswith("legacy:")
    assert result.tables is not None
    got = result.tables["c"].column("r").to_pylist()
    want = legacy["c"].column("r").to_pylist()
    assert [repr(v) for v in got] == [repr(v) for v in want]


def test_all_null_output_keeps_the_resident_type(tmp_path: Path) -> None:
    config, kwargs = _plan_parts({**_cases(tmp_path)["csv"], "null_probability": 1.0})
    result = _equal_to_legacy(config, kwargs)
    assert result.reason == "legacy:gen_legacy_lookup_all_null_output"
    assert result.tables is not None and result.tables["t"].schema.field("x").type == pa.null()


def test_a_zero_row_table_keeps_the_resident_type() -> None:
    from decoy_engine.generation._admission import classify_plan

    config = fx.config([fx.table("t", 0, [{"name": "x", "type": "lookup", "codeset": "hcpcs"}])])
    column = classify_plan(config).columns[0]
    assert (column.eligible, column.reason) == (False, "lookup_empty_table")


@pytest.mark.parametrize(
    ("values", "type_"),
    [
        ([1, 2, 3], pa.int16()),
        ([1, 2, 3], pa.uint8()),
        ([1.5, 2.5], pa.float32()),
        ([True, False], pa.bool_()),
        (["a", "b"], pa.large_string()),
    ],
)
def test_a_narrow_parquet_type_gives_the_resident_arrow_type(
    tmp_path: Path, values: list[Any], type_: pa.DataType
) -> None:
    config, kwargs = _plan_parts({"file": _parquet_list(tmp_path, values, type_)})
    result = _equal_to_legacy(config, kwargs)
    assert result.reason == "no_sink"
