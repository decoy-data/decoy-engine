"""What a `derived_aggregate` takes, by operation and by what the column holds.

Over text the operations join or compare the characters of the values. The rule is read on the
column the operation is handed, and before the run only where the config fixes that column's type.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import ExecutionError, reasons, run_config_only_checks, run_pipeline
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan.checks._literal_types import check_literal_types
from decoy_engine.transforms.derived_aggregate import (
    DerivedAggregateConfig,
    apply_derived_aggregate,
)
from tests.unit.execution._transform_testkit import (
    ENGINE_VERSION,
    single_table_config,
    validated,
    write_parquet,
)
from tests.unit.execution.test_c5c_a_gate_and_writers import _composite, _composite_ns, sup
from tests.unit.generation.relational._support import LINE_ID, per_parent, ref

CODE = reasons.plan.DERIVED_AGGREGATE_NEEDS_TYPE
SENTINEL = "Sentinel7f3a"
_DECIMAL = {"id": "decimal/plain/v1", "precision": 10, "scale": 2}
_DATE = {"id": "date/iso8601/v1"}


def _aggregate(op: str) -> dict[str, Any]:
    provider_config = {"op": op, "column": "v"}
    return {"name": "total", "strategy": "derived_aggregate", "provider_config": provider_config}


def _csv_config(tmp_path: Path, op: str, values: list[str], **typed: Any) -> dict[str, Any]:
    source = tmp_path / "t.csv"
    source.write_text("v,total\n" + "".join(f"{value},0\n" for value in values))
    return validated(
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "sources": {
                "t": {"type": "file", "format": "csv", "path": str(source), "has_header": True}
            },
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [{"name": "v", "strategy": "passthrough", **typed}, _aggregate(op)],
                }
            ],
        }
    )


def _text(values: list[str]) -> pa.Table:
    return pa.table({"v": values, "total": ["0"] * len(values)})


def _total(config: dict[str, Any], table: pa.Table) -> Any:
    result = run_pipeline(config, {"t": table}, engine_version=ENGINE_VERSION)
    return result.outputs["t"].column("total").to_pylist()[0]


@pytest.mark.parametrize("op", ["sum", "mean", "min", "max"])
def test_a_column_without_a_type_is_refused_before_the_run(tmp_path: Path, op: str) -> None:
    config = _csv_config(tmp_path, op, [SENTINEL, "2"])
    for run in (
        lambda: run_config_only_checks(config),
        lambda: run_pipeline(config, {"t": _text([SENTINEL, "2"])}, engine_version=ENGINE_VERSION),
    ):
        with pytest.raises(PlanCompileError) as caught:
            run()
        refused = caught.value
        assert (refused.code, refused.reference) == (CODE, "v")
        said = str(refused)
        assert SENTINEL not in said + refused.path
        assert "as integer" in said and "as decimal" in said and "as date" in said


def test_count_runs_over_a_column_without_a_type(tmp_path: Path) -> None:
    config = _csv_config(tmp_path, "count", ["a", "b"])
    run_config_only_checks(config)
    assert _total(config, _text(["a", "b"])) == 2


@pytest.mark.parametrize(
    "op, values, typed, expected",
    [
        (
            "sum",
            ["1", "2"],
            {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}},
            3,
        ),
        ("max", ["1.50", "2.25"], {"logical_type": "decimal", "parse_format": _DECIMAL}, "2.25"),
        (
            "min",
            ["2024-02-01", "2024-01-05"],
            {"logical_type": "date", "parse_format": _DATE},
            "2024-01-05",
        ),
    ],
)
def test_a_declared_type_runs(
    tmp_path: Path, op: str, values: list[str], typed: dict[str, Any], expected: Any
) -> None:
    config = _csv_config(tmp_path, op, values, **typed)
    run_config_only_checks(config)
    assert str(_total(config, _text(values))) == str(expected)


@pytest.mark.parametrize(
    "op, column, expected",
    [
        ("sum", pa.array([1, 2], pa.int64()), 3),
        ("max", pa.array([1.5, 2.5], pa.float64()), 2.5),
        ("min", pa.array([dt.date(2024, 2, 1), dt.date(2024, 1, 5)]), dt.date(2024, 1, 5)),
    ],
)
def test_a_number_or_date_of_the_source_runs(
    tmp_path: Path, op: str, column: pa.Array, expected: Any
) -> None:
    table = pa.table({"v": column, "total": column})
    columns = [{"name": "v", "strategy": "passthrough"}, _aggregate(op)]
    config = single_table_config(tmp_path, table, columns=columns)
    run_config_only_checks(config)
    assert _total(config, table) == expected


def test_a_text_column_of_a_parquet_source_is_refused_at_the_run(tmp_path: Path) -> None:
    table = _text(["a", "b"])
    source = write_parquet(tmp_path, table, "text_in")
    config = validated(
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "sources": {"t": {"type": "file", "format": "parquet", "path": source}},
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [{"name": "v", "strategy": "passthrough"}, _aggregate("sum")],
                }
            ],
        }
    )
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(config, {"t": table}, engine_version=ENGINE_VERSION)
    assert caught.value.code == CODE


def _redacted(tmp_path: Path, op: str, source: pa.Array, replacement: Any) -> tuple[Any, ...]:
    table = pa.table({"v": source, "total": source})
    redact = {"redact_with": replacement}
    columns = [{"name": "v", "strategy": "redact", "provider_config": redact}, _aggregate(op)]
    return single_table_config(tmp_path, table, columns=columns), table


def test_the_column_is_judged_as_the_rule_before_it_leaves_it(tmp_path: Path) -> None:
    config, table = _redacted(tmp_path, "sum", pa.array(["a", "b"]), 7)
    run_config_only_checks(config)
    assert _total(config, table) == 14


def test_text_that_a_rule_writes_is_refused_at_the_run(tmp_path: Path) -> None:
    config, table = _redacted(tmp_path, "min", pa.array([1, 2], pa.int64()), SENTINEL)
    run_config_only_checks(config)
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(config, {"t": table}, engine_version=ENGINE_VERSION)
    assert caught.value.code == CODE
    assert SENTINEL not in str(caught.value) + repr(caught.value)


@pytest.mark.parametrize("op", ["sum", "mean"])
def test_a_date_takes_no_sum(tmp_path: Path, op: str) -> None:
    column = pa.array([dt.date(2024, 2, 1), dt.date(2024, 1, 5)])
    table = pa.table({"v": column, "total": column})
    columns = [{"name": "v", "strategy": "passthrough"}, _aggregate(op)]
    config = single_table_config(tmp_path, table, columns=columns)
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(config, {"t": table}, engine_version=ENGINE_VERSION)
    assert caught.value.code == CODE


def _generated(tmp_path: Path, op: str, value: Any) -> dict[str, Any]:
    return validated(
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
            "tables": [
                {
                    "name": "t",
                    "row_count": 2,
                    "generate_columns": [
                        {"name": "v", "type": "constant", "value": value},
                        {"name": "total", "type": "derived_aggregate", "op": op, "column": "v"},
                    ],
                }
            ],
        }
    )


@pytest.mark.parametrize("op", ["sum", "mean", "min", "max"])
def test_a_generated_text_column_is_refused(tmp_path: Path, op: str) -> None:
    config = _generated(tmp_path, op, SENTINEL)
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(config, {}, engine_version=ENGINE_VERSION)
    assert caught.value.code == CODE
    assert SENTINEL not in str(caught.value) + repr(caught.value)


@pytest.mark.parametrize("op, expected", [("sum", 6), ("count", 2)])
def test_a_generated_number_runs(tmp_path: Path, op: str, expected: int) -> None:
    result = run_pipeline(_generated(tmp_path, op, 3), {}, engine_version=ENGINE_VERSION)
    assert result.outputs["t"].column("total").to_pylist() == [expected] * 2


@pytest.mark.parametrize(
    "op, values, taken",
    [
        ("sum", [1, None], True),
        ("sum", [True, False], True),
        ("sum", [None, None], True),
        ("sum", ["a"], False),
        ("sum", [b"a"], False),
        ("sum", [1, "a"], False),
        ("sum", [["a"]], False),
        ("mean", [dt.datetime(2024, 1, 1)], False),
        ("max", [dt.datetime(2024, 1, 1)], True),
        ("max", ["a"], False),
        ("count", ["a"], True),
    ],
)
def test_the_rule_by_operation_and_values(op: str, values: list[Any], taken: bool) -> None:
    config = DerivedAggregateConfig(op=op, column="v")
    series = pd.Series(values, dtype=object)
    if taken:
        apply_derived_aggregate(config, series)
        return
    with pytest.raises(PlanCompileError) as caught:
        apply_derived_aggregate(config, series)
    assert caught.value.code == CODE


def test_a_derived_text_column_is_refused_too(tmp_path: Path) -> None:
    config = _csv_config(tmp_path, "sum", ["a", "b"])
    config["tables"][0]["transforms"] = [{"op": "derive", "column": "w", "expression": "v + v"}]
    config["tables"][0]["columns"][1]["provider_config"]["column"] = "w"
    config["tables"][0]["columns"].append({"name": "w", "strategy": "passthrough"})
    with pytest.raises(PlanCompileError) as caught:
        run_pipeline(config, {"t": _text(["a", "b"])}, engine_version=ENGINE_VERSION)
    assert caught.value.code == CODE


def _over(tmp_path: Path, op: str, source: dict[str, Any], rows: int = 11) -> pa.Table:
    config = validated(
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
            "tables": [
                {
                    "name": "t",
                    "row_count": rows,
                    "generate_columns": [
                        {"name": "v", **source},
                        {"name": "total", "type": "derived_aggregate", "op": op, "column": "v"},
                    ],
                }
            ],
        }
    )
    return run_pipeline(config, {}, engine_version=ENGINE_VERSION).outputs["t"]


@pytest.mark.parametrize("op, expected", [("sum", 66), ("min", 1), ("max", 11), ("mean", 6.0)])
def test_a_sequence_is_calculated_as_numbers_and_stays_as_it_is(
    tmp_path: Path, op: str, expected: float
) -> None:
    out = _over(tmp_path, op, {"type": "sequence", "start": 1})
    assert out.column("total").to_pylist()[0] == expected
    assert out.column("v").to_pylist() == [str(i) for i in range(1, 12)]


@pytest.mark.parametrize(
    "faker_type, number", [("pyint", int), ("random_digit", int), ("pyfloat", float)]
)
def test_a_number_provider_is_calculated_as_numbers(
    tmp_path: Path, faker_type: str, number: type
) -> None:
    out = _over(tmp_path, "sum", {"type": "faker", "faker_type": faker_type})
    values = [number(v) for v in out.column("v").to_pylist()]
    assert out.column("total").to_pylist()[0] == pytest.approx(sum(values))


@pytest.mark.parametrize(
    "source",
    [
        {"type": "categorical", "categories": ["9", "10"]},
        {"type": "sequence", "start": 1, "prefix": "A"},
        {"type": "faker", "faker_type": "word"},
    ],
    ids=["number-texts", "prefixed-sequence", "words"],
)
def test_generated_text_is_refused(tmp_path: Path, source: dict[str, Any]) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _over(tmp_path, "max", source)
    assert caught.value.code == CODE


def test_count_takes_generated_text(tmp_path: Path) -> None:
    out = _over(tmp_path, "count", {"type": "faker", "faker_type": "word"}, rows=3)
    assert out.column("total").to_pylist() == [3] * 3


def test_a_mixed_list_is_refused(tmp_path: Path) -> None:
    with pytest.raises(PlanCompileError):
        _over(tmp_path, "max", {"type": "categorical", "categories": [1, "x"]})


# -- dates and declared output types of generated columns ------------------------------------------

_WINDOWED = [
    {"name": "start", "type": "categorical", "categories": ["2024-01-15", "2024-03-02"]},
    {"name": "v", "type": "windowed_date", "anchor": "start", "max_days": 30},
]
_DATE_SOURCES = {
    "windowed": _WINDOWED,
    "declared-category": [
        {
            "name": "v",
            "type": "categorical",
            "categories": ["2024-02-01", "2024-01-05"],
            "output_type": "date",
        }
    ],
    "declared-constant": [
        {"name": "v", "type": "constant", "value": "2024-01-05", "output_type": "date"}
    ],
}


def _generate(tmp_path: Path, op: str, sources: list[dict[str, Any]]) -> pa.Table:
    return _over_rows(tmp_path, op, sources, rows=12)


def _over_rows(tmp_path: Path, op: str, sources: list[dict[str, Any]], *, rows: int) -> pa.Table:
    total = {"name": "total", "type": "derived_aggregate", "op": op, "column": "v"}
    config = validated(
        {
            "version": 2,
            "global_settings": {"seed": 11},
            "targets": {
                "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "out.parquet")}
            },
            "tables": [{"name": "t", "row_count": rows, "generate_columns": [*sources, total]}],
        }
    )
    return run_pipeline(config, {}, engine_version=ENGINE_VERSION).outputs["t"]


@pytest.mark.parametrize("source", list(_DATE_SOURCES))
@pytest.mark.parametrize("op, pick", [("min", min), ("max", max)])
def test_min_and_max_of_generated_dates_stay_the_text_they_were(
    tmp_path: Path, source: str, op: str, pick: Any
) -> None:
    out = _generate(tmp_path, op, _DATE_SOURCES[source])
    values = [str(v) for v in out.column("v").to_pylist()]
    assert out.column("total").to_pylist() == [pick(values)] * 12
    assert out.schema.field("total").type == pa.string()


@pytest.mark.parametrize("source", list(_DATE_SOURCES))
@pytest.mark.parametrize("op", ["sum", "mean"])
def test_generated_dates_take_no_sum(tmp_path: Path, source: str, op: str) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _generate(tmp_path, op, _DATE_SOURCES[source])
    assert caught.value.code == CODE


def _numbers_as_text(output_type: str, categories: list[str]) -> list[dict[str, Any]]:
    column = {"name": "v", "type": "categorical", "categories": categories}
    return [{**column, "output_type": output_type}]


@pytest.mark.parametrize(
    "output_type, categories",
    [("int", ["9", "10"]), ("decimal(2)", ["9.50", "10.25"])],
)
@pytest.mark.parametrize("op, pick", [("sum", sum), ("min", min), ("max", max)])
def test_a_declared_number_output_type_is_calculated_with(
    tmp_path: Path, output_type: str, categories: list[str], op: str, pick: Any
) -> None:
    out = _generate(tmp_path, op, _numbers_as_text(output_type, categories))
    assert out.column("total").to_pylist()[0] == pick(out.column("v").to_pylist())


def test_a_faker_column_with_a_declared_output_type_is_summed(tmp_path: Path) -> None:
    source = [{"name": "v", "type": "faker", "faker_type": "numerify", "output_type": "int"}]
    out = _generate(tmp_path, "sum", source)
    assert out.column("total").to_pylist()[0] == sum(out.column("v").to_pylist())


def test_a_value_the_output_type_cannot_take_is_its_own_refusal(tmp_path: Path) -> None:
    source = [{"name": "v", "type": "constant", "value": SENTINEL, "output_type": "int"}]
    with pytest.raises(ExecutionError) as caught:
        _generate(tmp_path, "sum", source)
    assert caught.value.code == reasons.runtime.OUTPUT_TYPE_CAST_FAILED
    assert SENTINEL not in str(caught.value) + repr(caught.value)


# -- exact numbers and present values on the mask side ---------------------------------------------


def _masked(tmp_path: Path, op: str, column: pa.Array) -> list[Any]:
    total = pa.array([0] * len(column), pa.int64())
    table = pa.table({"v": column, "total": total})
    columns = [{"name": "v", "strategy": "passthrough"}, _aggregate(op)]
    config = single_table_config(tmp_path, table, columns=columns)
    result = run_pipeline(config, {"t": table}, engine_version=ENGINE_VERSION)
    return result.outputs["t"].column("total").to_pylist()


def test_a_sum_of_whole_numbers_is_exact(tmp_path: Path) -> None:
    column = pa.array([2**62, 2**62 - 1], pa.int64())
    assert _masked(tmp_path, "sum", column) == [2**63 - 1] * 2


def test_a_sum_past_the_integer_range_is_refused_not_wrapped(tmp_path: Path) -> None:
    with pytest.raises(PlanCompileError) as caught:
        _masked(tmp_path, "sum", pa.array([2**62, 2**62], pa.int64()))
    assert caught.value.code == reasons.plan.DERIVED_AGGREGATE_TOTAL_OUT_OF_RANGE
    assert str(2**62) not in str(caught.value) + repr(caught.value)


@pytest.mark.parametrize("op, pick", [("min", min), ("max", max)])
def test_a_date_column_with_a_blank(tmp_path: Path, op: str, pick: Any) -> None:
    days = [dt.date(2024, 2, 1), None, dt.date(2024, 1, 5)]
    want = pick(d for d in days if d is not None)
    assert _masked(tmp_path, op, pa.array(days, pa.date32())) == [want] * 3


@pytest.mark.parametrize("op, expected", [("sum", 7), ("min", 1), ("max", 3)])
def test_a_dictionary_of_numbers_is_calculated_with(tmp_path: Path, op: str, expected: int) -> None:
    column = pa.array([3, 1, 3, None], pa.int64()).dictionary_encode()
    assert _masked(tmp_path, op, column) == [expected] * 4


@pytest.mark.parametrize("op, expected", [("sum", 0), ("min", None), ("count", 0)])
def test_an_all_blank_column_gives_what_it_gave(
    tmp_path: Path, op: str, expected: int | None
) -> None:
    assert _masked(tmp_path, op, pa.array([None, None], pa.int64())) == [expected] * 2


def test_a_text_constant_with_a_number_output_type_is_summed(tmp_path: Path) -> None:
    source = [{"name": "v", "type": "constant", "value": "10", "output_type": "int"}]
    assert _generate(tmp_path, "sum", source).column("total").to_pylist() == [120] * 12


def test_a_child_counter_with_a_number_output_type_is_summed(tmp_path: Path) -> None:
    counter = {"name": "amount", "type": "sequence", "start": 1, "output_type": "int"}
    config = per_parent(orders=1, lines=4, line_cols=[LINE_ID, ref("oid", "orders"), counter])
    out = run_pipeline(config, {}, engine_version=ENGINE_VERSION).outputs
    assert out["orders"].column("total").to_pylist() == [10]


def test_the_declared_cast_is_what_the_aggregate_reads(tmp_path: Path) -> None:
    source = [{"name": "v", "type": "constant", "value": 1.25, "output_type": "decimal(1)"}]
    out = _over_rows(tmp_path, "sum", source, rows=2)
    assert out.column("v").to_pylist() == [Decimal("1.2")] * 2
    assert out.column("total").to_pylist() == [Decimal("2.4")] * 2


def test_a_timestamp_text_counts_as_its_date(tmp_path: Path) -> None:
    source = [
        {"name": "v", "type": "constant", "value": "2024-01-05T23:10:00", "output_type": "date"}
    ]
    out = _over_rows(tmp_path, "max", source, rows=2)
    assert out.column("total").to_pylist() == ["2024-01-05"] * 2


def test_an_aggregate_changes_no_other_column(tmp_path: Path) -> None:
    plan = sup.plan_of(
        {
            "n": sup.seed_of("formula", formula="len(str(value))"),
            "z": _composite(("n",), [{"column": "z", "provider": "person_first_name"}]),
            "zz": sup.seed_of("derived_aggregate", op="count", column="n"),
        }
    )
    table = pa.table({"n": pa.array([7, None], pa.int64()), "z": ["x", "x"], "zz": [0, 0]})
    out = sup.run(plan, table, namespaces=_composite_ns(("n", "z"))).outputs["t"]
    assert out.column("n")[0].as_py() == 3


class _RebindsToComposite:
    """A caller registry under which `bundle` writes every column it is coherent with."""

    def has(self, name: str) -> bool:
        return name == "bundle"

    def get_capabilities(self, name: str) -> Any:
        return SimpleNamespace(backend_type="composite")


def test_the_check_asks_the_run_s_registry_what_a_rule_writes(tmp_path: Path) -> None:
    config = _csv_config(tmp_path, "sum", ["1", "2"])
    config["tables"][0]["columns"].append(
        {"name": "w", "strategy": "faker", "provider": "bundle", "coherent_with": ["v"]}
    )
    with pytest.raises(PlanCompileError) as refused:
        check_literal_types(config, sources=NO_SOURCES)
    assert refused.value.code == CODE
    # Under the caller's registry `v` is written by that rule, so its type is not the source's.
    check_literal_types(config, sources=NO_SOURCES, registry=_RebindsToComposite())
