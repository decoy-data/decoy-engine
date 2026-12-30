"""A `filter` or `derive` of a masked table has no function of the expression language.

Each one, `concat` too, is refused with a text that says what to write. Text is joined with `+`.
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


@pytest.mark.parametrize("op", ["derive", "filter"])
@pytest.mark.parametrize(
    "expression",
    [
        "concat(a, b)",
        "concat(a, '-', b)",
        "a + concat(a, b)",
        "concat(1, 2)",
        "(v.fillna(0) + v.fillna(0)).abs() - concat(v.fillna(0), v.fillna(0)).abs()",
        'concat(v, concat("x", None))',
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
    table = _TEXTS.append_column("v", pa.array([2, 3, 4, 5, 6]))
    with pytest.raises(TransformError) as refused:
        _apply(expression, table, op)
    assert refused.value.problem == TypeProblem.GENERATE_ONLY_FUNCTION
    text = str(type_problem_text(refused.value.problem))
    assert "join text with +" in text and "truncate" in text and "when:" in text
    # A masked column with `strategy: derived` takes these functions, so it is not a generate rule.
    assert "filter and derive" in text and "generate" not in text
    assert text in str(refused.value)


def test_plus_joins_text_and_keeps_empty_cells_empty() -> None:
    made = _apply("a + '-' + b", _TEXTS).column("m").to_pylist()
    assert made == ["ab-cd", None, None, "-", "é-x"]
    assert _apply("a + b == 'abcd'", _TEXTS, "filter").num_rows == 1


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
def test_a_run_from_a_csv_file_is_refused_before_it_starts(tmp_path: Any, expression: str) -> None:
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
    with pytest.raises(PlanCompileError) as refused:
        run_pipeline(config, table, engine_version="test")
    assert refused.value.problem == TypeProblem.GENERATE_ONLY_FUNCTION
