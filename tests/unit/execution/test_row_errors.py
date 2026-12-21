"""S5 (Sprint 2 honesty pack): the row-error channel primitives.

TDD: written before the implementation. `RowError` / `RowErrorRecord` are
frozen; `StrategyContext.row_errors` is a mutable sink on an otherwise frozen
dataclass (trap T6: append, never reassign); the drain helper attributes
table + clears the sink.
"""

from __future__ import annotations

import dataclasses

import pytest

from decoy_engine.execution._row_errors import RowError, RowErrorRecord, drain_row_errors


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
        records = drain_row_errors(sink, table="orders")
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
        assert drain_row_errors(sink, table="orders") == ()
        assert sink == []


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

    @staticmethod
    def _rec(table: str, column: str, row: int) -> RowErrorRecord:
        return RowErrorRecord(
            table=table, column=column, row_index=row, trigger="mask_error", reason="r"
        )

    def test_note_keeps_recorded_positions_per_table_and_column(self) -> None:
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.note([self._rec("a", "x", 1), self._rec("a", "x", 4), self._rec("b", "x", 2)])
        assert fc.table("a").recorded == {"x": {1, 4}}
        assert fc.table("b").recorded == {"x": {2}}
        assert fc.table("c").recorded == {}

    def test_overlay_reads_only_the_named_table_and_row(self) -> None:
        import pyarrow as pa

        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.table("a").cells[1] = {"x": pa.array([2**53 + 1], pa.int64())}
        fc.table("b").cells[1] = {"x": pa.array([7], pa.int64())}
        assert fc.overlay("a", 1) == {"x": 2**53 + 1}
        assert fc.overlay("a", 0) == {}
        assert fc.overlay("zz", 1) == {}

    def test_repr_never_prints_a_cell_value(self) -> None:
        import pyarrow as pa

        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.table("a").cells = {1: {"x": pa.array([2**53 + 1], pa.int64())}}
        fc.note([self._rec("a", "x", 1)])
        assert "9007199254740993" not in repr(fc.table("a")) + repr(fc)

    def test_remap_drops_removed_rows_compacts_the_rest_and_leaves_other_tables(self) -> None:
        import pyarrow as pa

        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        for table in ("a", "b"):
            fc.table(table).cells = {
                0: {"x": pa.array([10], pa.int64())},
                2: {"x": pa.array([12], pa.int64())},
                3: {"x": pa.array([13], pa.int64())},
            }
        fc.remap("a", {0: 0, 3: 1})
        assert {r: c["x"].to_pylist() for r, c in fc.table("a").cells.items()} == {
            0: [10],
            1: [13],
        }
        assert set(fc.table("b").cells) == {0, 2, 3}

    def test_an_empty_map_drops_every_entry_of_the_table(self) -> None:
        import pyarrow as pa

        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.table("a").cells = {1: {"x": pa.array([1], pa.int64())}}
        fc.remap("a", {})
        assert fc.table("a").cells == {}

    def test_release_forgets_one_table(self) -> None:
        import pyarrow as pa

        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.table("a").cells = {1: {"x": pa.array([1], pa.int64())}}
        fc.table("b").cells = {1: {"x": pa.array([1], pa.int64())}}
        fc.release("a")
        assert fc.overlay("a", 1) == {} and fc.overlay("b", 1) == {"x": 1}

    def test_remap_failed_cells_applies_the_declared_kept_lists_once(self) -> None:
        import pyarrow as pa

        from decoy_engine.declared_casting._boundary import remap_failed_cells
        from decoy_engine.execution._row_errors import FailedCells

        fc = FailedCells()
        fc.table("a").cells = {
            1: {"x": pa.array([21], pa.int64())},
            3: {"x": pa.array([23], pa.int64())},
        }
        fc.table("b").cells = {1: {"x": pa.array([31], pa.int64())}}
        remap_failed_cells(fc, {"a": [0, 3]})  # row 1 removed, row 3 becomes row 1
        assert fc.overlay("a", 1) == {"x": 23} and fc.overlay("a", 3) == {}
        assert fc.overlay("b", 1) == {"x": 31}  # a table absent from kept is identity
