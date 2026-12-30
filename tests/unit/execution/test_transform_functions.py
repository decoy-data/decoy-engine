"""The functions of the expression language in `filter` and `derive`.

`concat` joins text exactly as `+` does. The other functions belong to a generate table and
are refused with a text that says what to write.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import apply_table_transforms
from decoy_engine.execution._transforms import TransformError
from decoy_engine.expressions import columns_read
from decoy_engine.reasons import TypeProblem, type_problem_text

_TEXTS = pa.table(
    {
        "a": pa.array(["ab", None, "ab", "", "é"]),
        "b": pa.array(["cd", "cd", None, "", "x"]),
    }
)


def _apply(expression: str, table: pa.Table, op: str = "derive") -> pa.Table:
    step: dict[str, Any] = {"op": op, "expression": expression}
    if op == "derive":
        step["column"] = "m"
    columns = [{"name": name, "strategy": "passthrough"} for name in table.column_names]
    config = {"tables": [{"name": "t", "columns": columns, "transforms": [step]}]}
    return apply_table_transforms(config, "t", table)


@pytest.mark.parametrize(
    ("joined", "added"),
    [
        ("concat(a, b)", "a + b"),
        ("concat(a, '-', b)", "a + '-' + b"),
        ("concat(a, concat(b, a)) + b", "a + b + a + b"),
        ('concat("<", a)', '"<" + a'),
    ],
)
def test_concat_gives_what_plus_gives_also_for_empty_cells(joined: str, added: str) -> None:
    got = _apply(joined, _TEXTS)
    assert got.column("m").to_pylist() == _apply(added, _TEXTS).column("m").to_pylist()
    assert got.schema == _apply(added, _TEXTS).schema


def test_concat_inside_a_condition_keeps_the_rows_that_plus_keeps() -> None:
    kept = _apply("concat(a, b) == 'abcd'", _TEXTS, "filter")
    assert kept.equals(_apply("a + b == 'abcd'", _TEXTS, "filter"))
    assert kept.num_rows == 1


@pytest.mark.parametrize(
    "expression",
    [
        "concat(n, n)",
        "concat(a, n)",
        "concat(n, a)",
        "concat(a, 1)",
        "concat(1, 2)",
        "concat(d, a)",
    ],
)
def test_concat_never_adds_and_refuses_what_is_no_text(expression: str) -> None:
    table = pa.table({"a": ["x"], "n": pa.array([2]), "d": pa.array([0], type=pa.date32())})
    with pytest.raises(TransformError) as refused:
        _apply(expression, table)
    assert refused.value.problem == TypeProblem.NUMBER_IN_TEXT


@pytest.mark.parametrize("op", ["derive", "filter"])
@pytest.mark.parametrize(
    "expression",
    [
        "slice(a, 0, 1)",
        "days_between(a, b)",
        "if(a == 'ab', a, b)",
        "a + if(a == 'ab', a, b)",
        "case_when(a == 'ab', a, b)",
        "slice('text', 0, 1)",
    ],
)
def test_a_function_of_a_generate_table_is_refused_by_what_to_write(
    op: str, expression: str
) -> None:
    with pytest.raises(TransformError) as refused:
        _apply(expression, _TEXTS, op)
    assert refused.value.problem == TypeProblem.GENERATE_ONLY_FUNCTION
    text = str(type_problem_text(refused.value.problem))
    assert "truncate" in text and "when:" in text
    assert text in str(refused.value)


@pytest.mark.parametrize(
    ("expression", "names"),
    [
        ("concat(a, b)", {"a", "b"}),
        ("if(a == 'ab', b, c)", {"a", "b", "c"}),
        ("not if(a, b, c)", {"a", "b", "c"}),
    ],
)
def test_the_columns_of_a_function_call_are_known(expression: str, names: set[str]) -> None:
    # A derive whose columns are unknown is reported as a column that the source lacks.
    assert columns_read(expression) == names


@pytest.mark.parametrize("expression", ["a if (b) else c", "(a) if (b) else c", "1 if (b) else 2"])
def test_a_conditional_is_not_read_as_a_call(expression: str) -> None:
    from decoy_engine.expressions._expression_types import parse_expression

    parsed = parse_expression(expression)
    assert parsed is not None
    assert type(parsed.body).__name__ == "IfExp"


@pytest.mark.parametrize("expression", ["concat(a, b)", "if(a == 'ab', a, b)", "slice(a, 0, 1)"])
def test_a_run_from_a_csv_file_judges_the_function_call(tmp_path: Any, expression: str) -> None:
    from decoy_engine import run_pipeline
    from decoy_engine.config import PipelineConfig
    from decoy_engine.plan import PlanCompileError

    source = tmp_path / "m.csv"
    source.write_text("a,b\nab,cd\n,cd\n")
    columns = [{"name": name, "strategy": "passthrough"} for name in ("a", "b", "m")]
    step = {"op": "derive", "column": "m", "expression": expression}
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 1},
            "sources": {
                "t": {"type": "file", "format": "csv", "has_header": True, "path": str(source)}
            },
            "tables": [{"name": "t", "columns": columns, "transforms": [step]}],
            "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
        }
    ).model_dump()
    table = {"t": pa.table({"a": pa.array(["ab", None]), "b": pa.array(["cd", "cd"])})}
    if expression.startswith("concat"):
        result = run_pipeline(config, table, engine_version="test")
        assert result.outputs["t"].column("m").to_pylist() == ["abcd", None]
        return
    with pytest.raises(PlanCompileError) as refused:
        run_pipeline(config, table, engine_version="test")
    assert refused.value.problem == TypeProblem.GENERATE_ONLY_FUNCTION


def _mixed() -> pa.Table:
    return pa.table(
        {
            "a": pa.array(["x", "y"]),
            "v": pa.array([2, 3]),
            "e": pa.array([None, None], pa.int64()),
            "blank": pa.array([None, None], pa.string()),
            "void": pa.array([None, None], pa.null()),
            "ok": pa.array([True, False]),
            "d": pa.array([0, 1], pa.date32()),
        }
    )


@pytest.mark.parametrize("op", ["derive", "filter"])
@pytest.mark.parametrize(
    "joined",
    [
        "concat(v.fillna(0), v.fillna(0))",
        "concat(v.fillna(0) + 1, v.fillna(0))",
        "concat(v.abs(), v.abs())",
        "concat(a, v.fillna(0))",
        "concat(e.fillna(0), e.fillna(0))",
        "concat(concat(v.fillna(0), v.fillna(0)), a)",
        "concat(a, concat(a, v.fillna(0)))",
        "concat(ok.fillna(False), ok.fillna(False))",
        "concat(v.fillna(0), v.fillna(0)) + v.fillna(0)",
    ],
)
def test_concat_refuses_a_computed_value_that_is_no_text(op: str, joined: str) -> None:
    expression = joined if op == "derive" else f"{joined} != 'q'"
    with pytest.raises(TransformError) as refused:
        _apply(expression, _mixed(), op)
    assert refused.value.problem == TypeProblem.NUMBER_IN_TEXT


@pytest.mark.parametrize("op", ["derive", "filter"])
@pytest.mark.parametrize(
    "expression",
    [
        "concat(v.fillna(0), v.fillna(0)) == 4",
        "concat(v.fillna(0), v.fillna(0)) + 1 == 5",
        "concat(d.fillna(d), d.fillna(d)) != 'q'",
    ],
)
def test_concat_of_computed_numbers_or_dates_is_never_added(op: str, expression: str) -> None:
    with pytest.raises(TransformError):
        _apply(expression, _mixed(), op)


@pytest.mark.parametrize(
    ("joined", "expected"),
    [
        ("concat(a + '!', a)", ["x!x", "y!y"]),
        ("concat(concat(a, '.'), a + a)", ["x.xx", "y.yy"]),
        ("concat(blank, a)", [None, None]),
        ("concat(a, void)", [None, None]),
    ],
)
def test_concat_takes_computed_text_and_missing_values(joined: str, expected: list[Any]) -> None:
    assert _apply(joined, _mixed()).column("m").to_pylist() == expected
    assert _apply(f"{joined} != 'q'", _mixed(), "filter").num_rows == 2


@pytest.mark.parametrize("column", ["a", "v"])
def test_a_call_that_plus_cannot_evaluate_is_refused_in_concat_too(column: str) -> None:
    text_call = f"{column}.astype('str')"
    for expression in (f"{text_call} + a", f"concat({text_call}, a)"):
        with pytest.raises(TransformError) as refused:
            _apply(expression, _mixed())
        assert refused.value.code == "derive_expression_error"
