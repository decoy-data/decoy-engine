"""S5 (Sprint 2 honesty pack): the row-error channel primitives.

TDD: written before the implementation. `RowError` / `RowErrorRecord` are
frozen; `StrategyContext.row_errors` is a mutable sink on an otherwise frozen
dataclass (trap T6: append, never reassign); the drain helper attributes
table + clears the sink.
"""

from __future__ import annotations

import dataclasses

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._row_errors import RowError, RowErrorRecord, drain_row_errors
from decoy_engine.execution.work_order import ExactOutputs


class TestRowErrorFrozen:
    def test_row_error_is_frozen(self) -> None:
        err = RowError(column="c", row_index=0, trigger="format_error", reason="not numeric")
        with pytest.raises(dataclasses.FrozenInstanceError):
            err.column = "other"  # type: ignore[misc]

    def test_row_error_record_is_frozen(self) -> None:
        rec = RowErrorRecord(
            table="t", column="c", row_index=0, trigger="format_error", reason="not numeric"
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            rec.table = "other"  # type: ignore[misc]


class TestDrainRowErrors:
    def test_drain_attributes_table_and_clears_sink(self) -> None:
        sink: list[RowError] = [
            RowError(column="c", row_index=0, trigger="format_error", reason="bad"),
            RowError(column="c", row_index=3, trigger="format_error", reason="bad2"),
        ]
        frame = pd.DataFrame({"c": ["x", "y", "z", "w"]})
        records = drain_row_errors(sink, table="orders", frame=frame, store=ExactOutputs())
        assert records == (
            RowErrorRecord(
                table="orders", column="c", row_index=0, trigger="format_error", reason="bad"
            ),
            RowErrorRecord(
                table="orders", column="c", row_index=3, trigger="format_error", reason="bad2"
            ),
        )
        assert sink == []  # drained

    def test_drain_empty_sink_returns_empty(self) -> None:
        sink: list[RowError] = []
        frame = pd.DataFrame({"c": ["x"]})
        assert drain_row_errors(sink, table="orders", frame=frame, store=ExactOutputs()) == ()
        assert sink == []
        assert frame["c"].tolist() == ["x"]


class TestStrategyContextRowErrorsSink:
    def test_ctx_row_errors_defaults_empty_and_is_appendable(self) -> None:
        from decoy_engine.execution._adapter import StrategyContext
        from decoy_engine.generation.pool._cache import PoolCache
        from decoy_engine.relationships import NamespaceRegistry, RelationshipGraph

        ctx = StrategyContext(
            registry=None,  # type: ignore[arg-type]
            pool_cache=PoolCache(),
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=NamespaceRegistry(bindings=()),
            job_seed=b"\x00" * 8,
        )
        assert ctx.row_errors == []
        ctx.row_errors.append(RowError(column="c", row_index=0, trigger="format_error", reason="x"))
        assert len(ctx.row_errors) == 1
        # Frozen dataclass forbids reassigning the field itself.
        with pytest.raises(dataclasses.FrozenInstanceError):
            ctx.row_errors = []  # type: ignore[misc]


class TestFailedCells:
    """E6b: the private per-run collection of exact failed cells."""

    def test_overlay_reads_only_the_named_table_and_row(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.keep("a", 1, "x", 2**53 + 1)
        fc.keep("b", 1, "x", 7)
        schema = pa.schema([("x", pa.null())])
        assert fc.overlay("a", 1, schema) == {"x": 2**53 + 1}
        assert fc.overlay("a", 0, schema) == {}
        assert fc.overlay("zz", 1, schema) == {}

    def test_repr_never_prints_a_cell_value(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.keep("a", 1, "x", 2**53 + 1)
        assert "9007199254740993" not in repr(fc)

    def test_remap_drops_removed_rows_compacts_the_rest_and_leaves_other_tables(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        schema = pa.schema([("x", pa.null())])
        for table in ("a", "b"):
            for row, value in ((0, 10), (2, 12), (3, 13)):
                fc.keep(table, row, "x", value)
        fc.remap("a", {0: 0, 3: 1})
        assert [fc.overlay("a", r, schema) for r in range(4)] == [{"x": 10}, {"x": 13}, {}, {}]
        assert [fc.overlay("b", r, schema) for r in (0, 2, 3)] == [{"x": 10}, {"x": 12}, {"x": 13}]

    def test_an_empty_map_drops_every_entry_of_the_table(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.keep("a", 1, "x", 1)
        fc.remap("a", {})
        assert fc.overlay("a", 1, pa.schema([("x", pa.null())])) == {}

    def test_release_forgets_one_table(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.keep("a", 1, "x", 1)
        fc.keep("b", 1, "x", 1)
        fc.release("a")
        schema = pa.schema([("x", pa.null())])
        assert fc.overlay("a", 1, schema) == {} and fc.overlay("b", 1, schema) == {"x": 1}

    def test_remap_failed_cells_applies_the_declared_kept_lists_once(self) -> None:
        from decoy_engine.declared_casting._boundary import remap_failed_cells
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.keep("a", 1, "x", 21)
        fc.keep("a", 3, "x", 23)
        fc.keep("b", 1, "x", 31)
        remap_failed_cells(fc, {"a": [0, 3]})  # row 1 removed, row 3 becomes row 1
        schema = pa.schema([("x", pa.null())])
        assert fc.overlay("a", 1, schema) == {"x": 23} and fc.overlay("a", 3, schema) == {}
        assert fc.overlay("b", 1, schema) == {"x": 31}  # a table absent from kept is identity
