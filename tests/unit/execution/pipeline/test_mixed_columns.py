"""The mixed-table assembler and the warning merge."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline._mixed_columns import merge_half_warnings
from decoy_engine.execution.pipeline._source_types import (
    empty_frame_for,
    table_from_pandas_keeping_source_types,
)

SOURCE = pa.table({"a": ["x", "y", "z"], "b": [1, 2, 3], "c": ["p", "q", "r"]})


def _build(
    *,
    untouched: set[str],
    native: dict[str, pa.Array] | None = None,
    python: pa.Table | None = None,
) -> pa.Table:
    return table_from_pandas_keeping_source_types(
        empty_frame_for(SOURCE),
        SOURCE,
        untouched,
        arrow_columns=native,
        python_half=python,
    )


def test_each_column_comes_from_its_half_and_created_columns_go_last() -> None:
    out = _build(
        untouched={"c"},
        native={"a": pa.array(["A", "B", "C"])},
        python=pa.table({"b": [10, 20, 30], "new": ["n", "n", "n"]}),
    )
    assert out.column_names == ["a", "b", "c", "new"]
    assert out.column("a").to_pylist() == ["A", "B", "C"]
    assert out.column("b").to_pylist() == [10, 20, 30]
    assert out.column("c").to_pylist() == ["p", "q", "r"]


def test_a_target_no_half_supplies_never_leaves_as_the_source_value() -> None:
    with pytest.raises(ExecutionError) as err:
        _build(untouched={"c"}, native={"a": pa.array(["A", "B", "C"])})
    assert err.value.code == reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH


def test_a_column_in_both_halves_is_refused() -> None:
    with pytest.raises(ExecutionError) as err:
        _build(
            untouched={"c"},
            native={"a": pa.array(["A", "B", "C"]), "b": pa.array([1, 2, 3])},
            python=pa.table({"b": [1, 2, 3]}),
        )
    assert err.value.code == reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH


@pytest.mark.parametrize("half", ["native", "python"])
def test_a_short_half_names_itself_and_holds_no_value(half: str) -> None:
    native = {"a": pa.array(["A", "B"] if half == "native" else ["A", "B", "C"])}
    python = pa.table({"b": [1, 2, 3] if half == "native" else [1, 2]})
    with pytest.raises(ExecutionError) as err:
        _build(untouched={"c"}, native=native, python=python)
    assert err.value.code == reasons.runtime.HANDLER_ROW_COUNT_CHANGED
    assert half in str(err.value)
    assert "'A'" not in str(err.value)


def _w(column: str | None, provider: str = "p") -> SimpleNamespace:
    return SimpleNamespace(column=column, provider=provider)


def test_warnings_follow_work_order_with_projection_last_and_python_projection_dropped() -> None:
    rank = {"a": 0, "b": 1, "c": 2}
    native = [_w("a"), _w("c"), _w(None, "output_projection")]
    python = [_w("b"), _w(None, "output_projection")]
    merged = merge_half_warnings(native, python, rank)
    assert [w.column for w in merged] == ["a", "b", "c", None]
    assert merged[-1].provider == "output_projection"


def test_empty_frame_has_the_source_rows_and_no_columns() -> None:
    frame = empty_frame_for(SOURCE)
    assert frame.shape == (3, 0)
    assert frame.index.equals(pd.RangeIndex(3))
