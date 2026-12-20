"""The mixed-table assembler and the warning merge."""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline import (
    ColumnPartition,
    _mixed_columns,
    assemble_mixed,
    merge_half_warnings,
)
from decoy_engine.execution.pipeline._source_types import (
    empty_frame_for,
    table_from_pandas_keeping_source_types,
)
from decoy_engine.execution.work_order.exact_outputs import ExactColumn

SOURCE = pa.table({"a": ["x", "y", "z"], "b": [1, 2, 3], "c": ["p", "q", "r"]})


def _build(
    *,
    untouched: set[str],
    native: dict[str, pa.Array] | None = None,
    python: pa.Table | None = None,
) -> pa.Table:
    exact = {
        name: ExactColumn(
            SOURCE.schema.field(name) if name in SOURCE.schema.names else pa.field(name, a.type), a
        )
        for name, a in (native or {}).items()
    }
    return table_from_pandas_keeping_source_types(
        empty_frame_for(SOURCE),
        SOURCE,
        untouched,
        arrow_columns=exact,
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
    # The half's name rode in the old prose; the text is now the catalog summary alone.
    assert str(err.value) == reasons.get("runtime", err.value.code).summary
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


def _fake_untouched(nodes: list[SimpleNamespace], names: list[str], *_a: object) -> set[str]:
    """Every source column no node in `nodes` writes, as the real function answers for scalars."""
    written = {c for n in nodes for c in n.columns}
    return {c for c in names if c not in written}


def _partition() -> ColumnPartition:
    native = SimpleNamespace(key="n", columns=("a",))
    python = SimpleNamespace(key="p", columns=("b",))
    return ColumnPartition("t", (native,), (python,), frozenset({"a"}), frozenset({"b"}))


def test_assembler_asks_for_untouched_columns_over_both_halves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_mixed_columns, "untouched_columns", _fake_untouched)
    out = assemble_mixed(
        SOURCE,
        _partition(),
        pa.table({"a": ["A", "B", "C"]}),
        pa.table({"b": [10, 20, 30]}),
        registry=None,
    )
    # A Python target must never be read back from the source as an untouched column.
    assert out.column("b").to_pylist() == [10, 20, 30]
    assert out.column("a").to_pylist() == ["A", "B", "C"]
    assert out.column("c").to_pylist() == ["p", "q", "r"]


def test_assembler_ignores_columns_the_python_half_returns_for_native_targets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_mixed_columns, "untouched_columns", _fake_untouched)
    out = assemble_mixed(
        SOURCE,
        _partition(),
        pa.table({"a": ["A", "B", "C"]}),
        # The oracle half still carries `a` and `c` as the source held them.
        pa.table({"a": ["x", "y", "z"], "b": [10, 20, 30], "c": ["p", "q", "r"]}),
        registry=None,
    )
    assert out.column("a").to_pylist() == ["A", "B", "C"]
    assert out.column("b").to_pylist() == [10, 20, 30]


def test_created_columns_follow_the_frame_columns_when_a_frame_is_given() -> None:
    frame = pd.DataFrame({"b": [10, 20, 30]})
    out = table_from_pandas_keeping_source_types(
        frame,
        SOURCE,
        {"c"},
        arrow_columns={"a": ExactColumn(SOURCE.schema.field("a"), pa.array(["A", "B", "C"]))},
        python_half=pa.table({"new": ["n", "n", "n"]}),
    )
    assert out.column_names == ["a", "b", "c", "new"]


def test_a_python_target_the_python_table_leaves_out_is_refused_not_read_from_the_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two Python targets, `b` and `d`; the Python table is the right length and holds `d` but not
    `b`. `b` is a target, so it is not an untouched source column and no half supplies it."""
    monkeypatch.setattr(_mixed_columns, "untouched_columns", _fake_untouched)
    source = SOURCE.append_column("d", pa.array(["u", "v", "w"]))
    native = SimpleNamespace(key="n", columns=("a",))
    py_b = SimpleNamespace(key="pb", columns=("b",))
    py_d = SimpleNamespace(key="pd", columns=("d",))
    partition = ColumnPartition(
        "t", (native,), (py_b, py_d), frozenset({"a"}), frozenset({"b", "d"})
    )
    with pytest.raises(ExecutionError) as err:
        assemble_mixed(
            source,
            partition,
            pa.table({"a": ["A", "B", "C"]}),
            pa.table({"d": ["D", "E", "F"]}),
            registry=None,
        )
    assert err.value.code == reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH


def test_the_python_halfs_timings_and_metrics_join_the_chunk_result() -> None:
    from decoy_engine.execution._adapter import ExecutionResult
    from decoy_engine.execution.native.chunked._mixed_route import merge_python_result
    from decoy_engine.instrumentation.timing import StrategyTimingRecord

    def record(column: str) -> StrategyTimingRecord:
        return StrategyTimingRecord(
            strategy_type="s", column=column, elapsed_ms=1.0, peak_memory_delta_kb=0
        )

    native = ExecutionResult(
        outputs={"t": pa.table({"a": [1]})},
        timings=(record("a"),),
        boundary_conversion_ms=1.5,
        quality_metrics={
            "chunked_route": {
                "table": "t",
                "columns": [
                    {"column": "a", "elapsed_ms": 0.5},
                    {"column": "b", "elapsed_ms": 0.0},
                ],
            }
        },
    )
    python = ExecutionResult(
        outputs={"t": pa.table({"b": [1]})},
        timings=(record("b"),),
        boundary_conversion_ms=2.0,
        quality_metrics={
            "chunked_route": {"table": "other"},
            "code_set_corpora": [{"column": "b"}],
            "date_preserve": [{"table": "t", "column": "b", "preserved_rows": 3}],
        },
    )
    merged = merge_python_result(native, python)
    assert [t.column for t in merged.timings] == ["a", "b"]
    assert merged.boundary_conversion_ms == 3.5
    columns = {c["column"]: c for c in merged.quality_metrics["chunked_route"]["columns"]}
    assert columns["a"] == {"column": "a", "elapsed_ms": 0.5}
    assert columns["b"] == {"column": "b", "elapsed_ms": 1.0, "preserved_rows": 3}
    assert merged.quality_metrics["code_set_corpora"] == [{"column": "b"}]
    assert merged.quality_metrics["date_preserve"][0]["preserved_rows"] == 3
