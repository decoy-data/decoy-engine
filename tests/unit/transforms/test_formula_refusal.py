"""EXPR-ENGINE P2 (AT-P2a, AT-P2c): a failing mask formula row is refused, value-free.

The error names the table, the column and the global row number, and a fixed reason word. It
never carries the cell: the original exception is not chained, and nothing is logged.
"""

from __future__ import annotations

import ast
import logging
from collections.abc import Iterator
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ExecutionError
from decoy_engine.transforms.formula import FormulaStrategy
from tests._refusal_text import assert_summary_text
from tests.unit.execution import _c5c_a_support as sup

CANARY = "CANARY-7731"
_EXPECTED = "mask formula evaluation failed at table 't', column 'c', row {row}: an operand value is invalid"


def _chain(exc: BaseException) -> Iterator[BaseException]:
    seen: set[int] = set()
    stack: list[BaseException | None] = [exc]
    while stack:
        e = stack.pop()
        if e is None or id(e) in seen:
            continue
        seen.add(id(e))
        yield e
        stack += [e.__cause__, e.__context__]


def _assert_value_free(exc: ExecutionError, caplog: pytest.LogCaptureFixture, row: int) -> None:
    assert exc.code == reasons.runtime.MASK_FORMULA_EVALUATION_FAILED
    assert_summary_text(exc)
    assert CANARY not in str(exc)
    assert exc.__cause__ is None
    assert exc.__context__ is None
    for link in _chain(exc):
        assert CANARY not in repr(link.args)
    assert CANARY not in caplog.text


def _handler_plan(when: str | None = None) -> Any:
    return sup.plan_of(
        {
            "c": sup.seed_of("formula", when=when, formula="int(value)"),
            "g": sup.seed_of("passthrough"),
        }
    )


def test_direct_apply_names_the_row_and_hides_the_cell(caplog: pytest.LogCaptureFixture) -> None:
    cells = pd.Series(["1", "2", "3", "4", CANARY, "6"])
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        FormulaStrategy().apply(cells, {"formula": "int(value)", "column": "c"}, table="t")
    _assert_value_free(caught.value, caplog, row=4)


def test_handler_at_a_chunk_offset_names_the_global_row(caplog: pytest.LogCaptureFixture) -> None:
    table = pa.table(
        {"c": ["1", "2", "3", "4", CANARY, "6"], "g": pa.array([0] * 6, type=pa.int64())}
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        sup.run(_handler_plan(), table, row_offset=1000)
    _assert_value_free(caught.value, caplog, row=1004)


def test_gated_job_names_the_global_row_not_the_selected_ordinal(
    caplog: pytest.LogCaptureFixture,
) -> None:
    selected = {2, 500, 1004}
    cells = ["5"] * 1005
    cells[1004] = CANARY
    gate = [1 if i in selected else 0 for i in range(1005)]
    table = pa.table({"c": cells, "g": pa.array(gate, type=pa.int64())})
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        sup.run(_handler_plan(when="g == 1"), table)
    _assert_value_free(caught.value, caplog, row=1004)


def test_a_formula_that_parses_once_per_column(monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-P2c: the formula is parsed once for the column, never once per row."""
    formula = "int(value) + 1"
    parsed: list[str] = []
    real = ast.parse

    def spy(source: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(source, str) and source.strip() == formula:
            parsed.append(source)
        return real(source, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", spy)
    plan = sup.plan_of(
        {"c": sup.seed_of("formula", formula=formula), "g": sup.seed_of("passthrough")}
    )
    table = pa.table(
        {"c": [str(i) for i in range(10_000)], "g": pa.array([0] * 10_000, type=pa.int64())}
    )
    out = sup.column(sup.run(plan, table), name="c")
    assert [float(v) for v in out[:3]] == [1.0, 2.0, 3.0]
    assert len(parsed) == 1


@pytest.mark.parametrize("formula", ["value +", "lambda: 1"])
def test_handler_refuses_an_unusable_formula_before_any_row(
    formula: str, caplog: pytest.LogCaptureFixture
) -> None:
    cells = pd.Series([CANARY, "b"])
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        FormulaStrategy().apply(cells, {"formula": formula, "column": "c"})
    assert caught.value.code == "mask.formula_invalid"
    assert CANARY not in str(caught.value)
    assert formula not in str(caught.value)
    assert CANARY not in caplog.text
