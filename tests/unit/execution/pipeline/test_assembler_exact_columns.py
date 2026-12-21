"""TYPE-ROUNDTRIP S1: the assembler takes `ExactColumn` entries (AT-9, AT-18).

An exact column is written under its source type with no field metadata at any depth, and
a column whose type carries child field metadata falls back to the frame path.
"""

from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from decoy_engine.execution.work_order.exact_outputs import ExactColumn
from tests.unit.execution.strategies import _shuffle_exact_support as sup

CANARY = "zq-canary-raw-sample"
ROUTES = ["full", "sequential"]


def test_at9_a_short_exact_column_raises_with_counts_only() -> None:
    source = pa.table({"a": ["zq-secret-1", "zq-secret-2", "zq-secret-3"], "b": [1, 2, 3]})
    short = ExactColumn(pa.field("a", pa.string()), pa.array(["zq-secret-1", "zq-secret-2"]))
    frame = source.to_pandas()[["b"]]
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(frame, source, {"b"}, arrow_columns={"a": short})
    assert exc.value.code == "output_assembly_rows_changed"
    # The row counts are not public text: the message is the catalog summary of the code.
    assert str(exc.value) == reasons.get("runtime", "output_assembly_rows_changed").summary
    assert "zq-secret" not in str(exc.value)


def test_an_exact_large_string_column_leaves_as_string() -> None:
    source = pa.table({"a": pa.array(["x", "y"], pa.large_string()), "b": [1, 2]})
    exact = ExactColumn(
        source.schema.field("a"), pa.chunked_array([pa.array(["y", "x"], pa.large_string())])
    )
    out = table_from_pandas_keeping_source_types(
        source.to_pandas()[["a", "b"]], source, {"b"}, arrow_columns={"a": exact}
    )
    assert out.schema.field("a").type == pa.string()
    assert out.column("a").to_pylist() == ["y", "x"]


def test_an_exact_column_with_child_field_metadata_takes_the_frame_path() -> None:
    child = pa.struct([pa.field("a", pa.int16(), metadata={"k": CANARY})])
    source = pa.table({"a": pa.array([{"a": 1}, {"a": 2}], child), "b": [1, 2]})
    exact = ExactColumn(source.schema.field("a"), source.column("a"))
    frame = pd.DataFrame({"a": [{"a": 2}, {"a": 1}], "b": [1, 2]})
    out = table_from_pandas_keeping_source_types(frame, source, {"b"}, arrow_columns={"a": exact})
    assert sup.metadata_anywhere(out.schema.field("a").type) == []
    assert out.column("a").to_pylist() == [{"a": 2}, {"a": 1}]


@pytest.mark.parametrize("route", ROUTES)
def test_at18_top_level_field_metadata_is_scrubbed(route: str) -> None:
    field = pa.field("c", pa.int64(), metadata={"note": CANARY})
    values = pa.array([2**53 + 1, 5, None, 7, 11, 13], pa.int64())
    table = pa.table({"c": values}, schema=pa.schema([field]))
    out = sup.run_one(table, route)
    assert out.schema.field("c").type == pa.int64()
    assert out.schema.field("c").metadata is None
    assert CANARY not in out.schema.to_string(show_field_metadata=True)
    assert "c" in [c["name"] for c in out.schema.pandas_metadata["columns"]]
    out.validate(full=True)


@pytest.mark.parametrize("route", ROUTES)
def test_at18_nested_child_metadata_keeps_todays_path_and_leaks_nothing(route: str) -> None:
    child = pa.struct([pa.field("a", pa.int16(), metadata={"k": CANARY})])
    column = pa.array([{"a": i} for i in range(5)] + [None], child)
    out = sup.run_one(pa.table({"c": column}), route)
    got = out.column("c")
    assert str(got.type) == PIN_NESTED_TYPE
    for t in [out.schema.field("c").type, got.type, *(chunk.type for chunk in got.chunks)]:
        assert sup.metadata_anywhere(t) == []
    assert CANARY not in out.schema.to_string(show_field_metadata=True)
    out.validate(full=True)


PIN_NESTED_TYPE = "struct<a: int64>"


_MARKER = "zq-private-marker"


@pytest.mark.parametrize("with_source", [False, True])
def test_a_mixed_masked_column_is_refused_without_a_value(with_source: bool) -> None:
    """The backstop behind the gated write: the same mixed frame, injected past it, on both
    assembler branches (no source, and a source with the written column)."""
    source = pa.table({"c": [_MARKER, "b"], "k": [1, 2]}) if with_source else None
    frame = pd.DataFrame({"c": pd.Series([7, _MARKER], dtype=object), "k": [1, 2]})
    untouched = {"k"} if with_source else set()
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(frame, source, untouched)
    assert exc.value.code == "masked_output_not_convertible"
    assert exc.value.column == "c"
    assert _MARKER not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_the_mixed_order_string_first_is_refused_too() -> None:
    frame = pd.DataFrame({"c": pd.Series([_MARKER, 7], dtype=object)})
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(frame, None, set())
    assert exc.value.code == "masked_output_not_convertible"
    assert _MARKER not in str(exc.value)


def test_a_frame_no_single_column_explains_names_no_column() -> None:
    # Each column converts alone; the table as a whole has a duplicate name.
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(
            pd.DataFrame([[1, 2]], columns=["a", "a"]), None, set()
        )
    assert exc.value.code == "masked_output_not_convertible"
    assert exc.value.column is None


class TestRecordedFailedCells:
    """E6b: the assembler sets aside recorded cells that alone stop a column converting."""

    BIG = 2**53 + 1

    def _source(self) -> pa.Table:
        return pa.table({"code": pa.array([101, self.BIG, None], pa.int64())})

    def _frame(self, cells: list[object]) -> pd.DataFrame:
        return pd.DataFrame({"code": pd.Series(cells, dtype=object)})

    def _run(self, cells: list[object], recorded: set[int] | None, **kw: object) -> tuple:  # type: ignore[type-arg]
        from decoy_engine.execution._row_errors import TableCells

        view = TableCells(recorded={"code": recorded} if recorded else {})
        out = table_from_pandas_keeping_source_types(
            self._frame(cells),
            kw.pop("source", self._source()),
            set(),
            failed_cells=view,
            **kw,  # type: ignore[arg-type]
        )
        return out, view

    def test_a_recorded_cell_is_captured_exactly_and_survivors_are_strings(self) -> None:
        out, view = self._run(["102", self.BIG, None], {1})
        assert out.schema.field("code").type == pa.string()
        assert out.column("code").to_pylist() == ["102", None, None]
        assert view.cells[1]["code"].type == pa.int64()
        assert view.cells[1]["code"].to_pylist() == [self.BIG]

    def test_no_recorded_position_keeps_the_coded_refusal(self) -> None:
        with pytest.raises(ExecutionError) as exc:
            self._run(["102", self.BIG, None], None)
        assert exc.value.code == "masked_output_not_convertible"
        assert exc.value.column == "code"

    def test_an_unrecorded_conflict_still_refuses_and_captures_nothing(self) -> None:
        from decoy_engine.execution._row_errors import TableCells

        view = TableCells(recorded={"code": {0}})
        with pytest.raises(ExecutionError) as exc:
            table_from_pandas_keeping_source_types(
                self._frame(["102", self.BIG, "103"]), self._source(), set(), failed_cells=view
            )
        assert exc.value.code == "masked_output_not_convertible"
        assert view.cells == {}

    def test_a_column_that_converts_is_untouched_and_captures_nothing(self) -> None:
        from decoy_engine.execution._row_errors import TableCells

        cells = ["102", "103", None]
        view = TableCells(recorded={"code": {1}})
        with_view = table_from_pandas_keeping_source_types(
            self._frame(cells), self._source(), set(), failed_cells=view
        )
        plain = table_from_pandas_keeping_source_types(self._frame(cells), self._source(), set())
        assert with_view.equals(plain)
        assert with_view.schema.equals(plain.schema, check_metadata=True)
        assert view.cells == {}

    def test_positions_are_positional_not_index_labels(self) -> None:
        index = pd.Index([1, 0, 2])
        source = pa.Table.from_pandas(
            pd.DataFrame({"code": pd.array([101, self.BIG, None], dtype="Int64")}, index=index),
            preserve_index=True,
        )
        out, view = self._run(["102", self.BIG, None], {1}, source=source, kept_index=index)
        assert view.cells[1]["code"].to_pylist() == [self.BIG]
        assert 0 not in view.cells
        assert out.column("code").to_pylist()[0] == "102"

    def test_a_value_beyond_uint64_is_refused_without_its_text(self) -> None:
        with pytest.raises(ExecutionError) as exc:
            self._run(["102", 2**64 + 424242, None], {1})
        assert exc.value.code == "masked_output_not_convertible"
        assert "424242" not in str(exc.value)
        assert exc.value.__cause__ is None

    def test_every_non_null_cell_set_aside_leaves_an_all_null_column(self) -> None:
        out, view = self._run([self.BIG, "x", None], {0, 1})
        assert out.column("code").null_count == 3
        assert view.cells[0]["code"].to_pylist() == [self.BIG]
        assert view.cells[1]["code"].to_pylist() == ["x"]

    def test_a_non_failed_column_is_never_inspected(self) -> None:
        from decoy_engine.execution._row_errors import TableCells

        source = pa.table({"code": [1, 2, 3], "other": ["a", "b", "c"]})
        frame = pd.DataFrame({"code": ["x", self.BIG, None], "other": ["p", "q", "r"]})
        view = TableCells(recorded={"other": {1}})
        with pytest.raises(ExecutionError) as exc:
            table_from_pandas_keeping_source_types(frame, source, set(), failed_cells=view)
        assert exc.value.column == "code"
