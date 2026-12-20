"""N8: a read keeps the proven type of a gated nested write (EXACT-PRODUCED-INTS E3).

A gated write proves the complete nested column. A later node that only reads it must not lose
that type: the final frame supplies the values and the proof supplies the Arrow type. Values are
synthetic. The `test_n8_parent_` tests need no new symbol, so they run on the parent commit.
"""

from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline import _source_types as source_types
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from decoy_engine.execution.work_order.exact_outputs import ExactColumn, ExactOutputs, ProvenType
from decoy_engine.internal.exact_values import _typed
from tests.unit.execution.exact_values._n8_types import ELIGIBLE, INELIGIBLE
from tests.unit.execution.test_gated_string_on_numeric import _run_two
from tests.unit.execution.work_order.test_exact_outputs import op

U64 = 2**64 - 1
_TEXT = "-".join(["zq", "text", "marker"])
_NAMED_READ: dict[str, Any] = {"writes": frozenset({"d"}), "named_reads": frozenset({"c"})}


def _proved_then_read(proven: pa.Array, cells: list[Any], later: dict[str, Any]) -> pa.Table:
    """The store-to-assembler handoff of a gated write of `c` followed by a node doing `later`."""
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), len(proven))
    store.record_column("t", "c", pa.chunked_array([proven]))
    store.end_node()
    store.begin_node(op(**later), len(proven))
    store.end_node()
    column = pd.Series(cells, dtype=object)
    frame = pd.DataFrame({"c": column, "d": [0] * len(cells)})
    source = pa.table({"c": pa.array([[1]] * len(cells), proven.type), "d": [0] * len(cells)})
    return table_from_pandas_keeping_source_types(
        frame,
        source,
        set(),
        arrow_columns=store.take_arrow_columns("t", source, frame.columns),
    )


def test_n8_parent_a_read_keeps_the_unsigned_maximum_beside_a_null_child_and_a_null_row() -> None:
    cells = [[U64, None], [5], None]
    proven = pa.array(cells, pa.list_(pa.uint64()))
    out = _proved_then_read(proven, cells, _NAMED_READ).column("c")
    values = out.to_pylist()
    assert out.type == pa.list_(pa.uint64())
    assert values == [[U64, None], [5], None]
    assert type(values[0][0]) is int
    assert [v is None for v in values] == [False, False, True]
    assert [v is None for v in values[0]] == [False, True]


def test_n8_parent_a_read_keeps_a_narrow_width() -> None:
    cells = [[7, None], [5], None]
    proven = pa.array(cells, pa.list_(pa.int32()))
    out = _proved_then_read(proven, cells, _NAMED_READ).column("c")
    assert out.type == pa.list_(pa.int32())
    assert out.to_pylist() == [[7, None], [5], None]


# The store: which proofs a read keeps, and what it hands the assembler


def _nodes(
    *steps: dict[str, Any] | pa.ChunkedArray, table: str = "t", rows: int = 3
) -> ExactOutputs:
    """Run nodes in order: a chunked array is a gated write of `c` that proves it, a dict is a
    node with those `op` arguments."""
    store = ExactOutputs()
    for step in steps:
        if isinstance(step, dict):
            store.begin_node(op(table=table, **step), rows)
        else:
            store.begin_node(op(table=table, writes=frozenset({"c"})), rows)
            store.record_column(table, "c", step)
        store.end_node()
    return store


_PROOF = pa.chunked_array([pa.array([[1, None], [2], None], pa.list_(pa.int32()))])
_SOURCE = pa.table({"c": pa.array([[5], [6], [7]], pa.list_(pa.int32())), "d": [0, 0, 0]})
_COLUMNS = ("c", "d")


def _taken(store: ExactOutputs, table: str = "t") -> dict[str, Any]:
    return store.take_arrow_columns(table, _SOURCE, _COLUMNS)


def _only_type(taken: dict[str, Any], column: str = "c") -> None:
    assert list(taken) == [column]
    assert isinstance(taken[column], ProvenType)
    assert taken[column].field.equals(pa.field(column, _PROOF.type))
    assert not hasattr(taken[column], "array")


_READS: dict[str, dict[str, Any]] = {
    "named_read": {"writes": frozenset({"d"}), "named_reads": frozenset({"c"})},
    "unknown_read": {"writes": frozenset({"d"}), "reads_unknown": True},
}


@pytest.mark.parametrize("read", list(_READS))
def test_n8_a_read_keeps_the_proven_type_and_drops_the_array(read: str) -> None:
    _only_type(_taken(_nodes(_PROOF, _READS[read])))


@pytest.mark.parametrize("read", list(_READS))
@pytest.mark.parametrize("name", list(INELIGIBLE))
def test_n8_a_read_of_an_ineligible_proof_drops_it_as_before(read: str, name: str) -> None:
    store = _nodes(pa.chunked_array([pa.nulls(3, INELIGIBLE[name])]), _READS[read])
    assert _taken(store) == {}


@pytest.mark.parametrize("read", list(_READS))
@pytest.mark.parametrize("name", list(ELIGIBLE))
def test_n8_a_read_of_an_eligible_proof_keeps_it(read: str, name: str) -> None:
    arrow_type = ELIGIBLE[name]
    store = _nodes(pa.chunked_array([pa.nulls(3, arrow_type)]), _READS[read])
    taken = _taken(store)
    assert isinstance(taken["c"], ProvenType)
    assert taken["c"].field.type == arrow_type


def test_n8_a_mixed_leaf_struct_keeps_its_earlier_path_after_a_read() -> None:
    mixed = pa.struct([("a", pa.int64()), ("b", pa.string())])
    store = _nodes(pa.chunked_array([pa.nulls(3, mixed)]), _READS["named_read"])
    assert _taken(store) == {}


def test_n8_a_gather_does_not_survive_a_read() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.gather("t", "c", np.array([2, 0, 1], dtype=np.int64))
    store.end_node()
    store.begin_node(op(**_READS["named_read"]), 3)
    store.end_node()
    assert store.take_arrow_columns("t", pa.table({"c": [1, 2, 3], "d": [0, 0, 0]}), _COLUMNS) == {}


def test_n8_a_gather_survives_a_node_that_does_not_name_it() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.gather("t", "c", np.array([2, 0, 1], dtype=np.int64))
    store.end_node()
    store.begin_node(op(writes=frozenset({"d"}), named_reads=frozenset({"e"})), 3)
    store.end_node()
    taken = store.take_arrow_columns("t", pa.table({"c": [1, 2, 3], "d": [0, 0, 0]}), _COLUMNS)
    assert isinstance(taken["c"], ExactColumn)


def test_n8_two_named_reads_then_an_unknown_read_keep_both_types() -> None:
    other = pa.chunked_array([pa.array([[9], None, [8]], pa.list_(pa.uint8()))])
    store = ExactOutputs()
    for column, proof in (("c", _PROOF), ("e", other)):
        store.begin_node(op(writes=frozenset({column})), 3)
        store.record_column("t", column, proof)
        store.end_node()
    for later in (
        {"writes": frozenset({"d"}), "named_reads": frozenset({"c"})},
        {"writes": frozenset({"d"}), "named_reads": frozenset({"e"})},
        {"writes": frozenset({"d"}), "reads_unknown": True},
    ):
        store.begin_node(op(**later), 3)
        store.end_node()
    taken = store.take_arrow_columns("t", _SOURCE, ("c", "d", "e"))
    assert {k: type(v) for k, v in taken.items()} == {"c": ProvenType, "e": ProvenType}
    assert taken["e"].field.type == pa.list_(pa.uint8())


def test_n8_an_unknown_read_changes_only_its_own_table() -> None:
    store = ExactOutputs()
    for table in ("t", "u"):
        store.begin_node(op(table=table, writes=frozenset({"c"})), 3)
        store.record_column(table, "c", _PROOF)
        store.end_node()
    store.begin_node(op(table="u", writes=frozenset({"d"}), reads_unknown=True), 3)
    store.end_node()
    assert isinstance(_taken(store, "t")["c"], ExactColumn)
    assert isinstance(_taken(store, "u")["c"], ProvenType)


def test_n8_a_read_on_another_table_leaves_a_proof_alone() -> None:
    store = _nodes(_PROOF)
    store.begin_node(op(table="u", **_READS["named_read"]), 3)
    store.end_node()
    assert isinstance(_taken(store)["c"], ExactColumn)


def test_n8_a_write_removes_both_kinds_of_proof_even_when_the_node_reads_the_column() -> None:
    overlap = {"writes": frozenset({"c"}), "named_reads": frozenset({"c"})}
    assert _taken(_nodes(_PROOF, overlap)) == {}
    assert _taken(_nodes(_PROOF, _READS["named_read"], overlap)) == {}
    assert _taken(_nodes(_PROOF, _READS["named_read"], {"writes": frozenset({"c"})})) == {}


def test_n8_a_wildcard_write_drops_the_table_whatever_it_holds() -> None:
    assert _taken(_nodes(_PROOF, {"wildcard": True})) == {}
    assert _taken(_nodes(_PROOF, _READS["named_read"], {"wildcard": True})) == {}


def test_n8_a_fresh_proof_replaces_a_kept_type_and_is_kept_as_an_array() -> None:
    fresh = pa.chunked_array([pa.array([[4], [5], [6]], pa.list_(pa.int16()))])
    taken = _taken(_nodes(_PROOF, _READS["named_read"], fresh))
    assert isinstance(taken["c"], ExactColumn)
    assert taken["c"].array is fresh


def test_n8_a_kept_type_is_consumed_once() -> None:
    store = _nodes(_PROOF, _READS["named_read"])
    assert list(_taken(store)) == ["c"]
    assert _taken(store) == {}


def test_n8_a_kept_type_for_a_column_the_frame_lost_is_discarded() -> None:
    store = _nodes(_PROOF, _READS["named_read"])
    assert store.take_arrow_columns("t", _SOURCE, ("d",)) == {}
    assert store.take_arrow_columns("t", _SOURCE, ("c", "d")) == {}


# The assembler: the type is kept, every value is the final frame's


def _assemble(
    store: ExactOutputs, frame: pd.DataFrame, source: pa.Table = _SOURCE, **kw: Any
) -> pa.Table:
    return table_from_pandas_keeping_source_types(
        frame,
        source,
        set(),
        arrow_columns=store.take_arrow_columns("t", source, frame.columns),
        **kw,
    )


def _frame(cells: list[Any], extra: dict[str, Any] | None = None) -> pd.DataFrame:
    data: dict[str, Any] = {"c": pd.Series(cells, dtype=object), "d": [0] * len(cells)}
    return pd.DataFrame(data | (extra or {}))


def test_n8_a_changed_cell_is_delivered_at_the_proven_width() -> None:
    store = _nodes(_PROOF, _READS["named_read"])
    out = _assemble(store, _frame([[9], [8, None], None]))
    assert out.schema.field("c").type == pa.list_(pa.int32())
    assert out.column("c").to_pylist() == [[9], [8, None], None]


def test_n8_a_kept_type_does_not_replay_the_old_array() -> None:
    store = _nodes(_PROOF, _READS["named_read"])
    out = _assemble(store, _frame([[100], [200], [300]]))
    assert out.column("c").to_pylist() == [[100], [200], [300]]


def test_n8_a_surviving_array_proof_is_published_as_before() -> None:
    out = _assemble(_nodes(_PROOF), _frame([[100], [200], [300]]))
    assert out.column("c").to_pylist() == [[1, None], [2], None]


def test_n8_a_created_column_keeps_its_place_under_a_kept_type() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"z"})), 3)
    store.record_column("t", "z", _PROOF)
    store.end_node()
    store.begin_node(op(writes=frozenset({"d"}), named_reads=frozenset({"z"})), 3)
    store.end_node()
    frame = pd.DataFrame({"c": [1, 2, 3], "z": pd.Series([[1], [2], None], dtype=object), "d": 0})
    source = pa.table({"c": [1, 2, 3], "d": [0, 0, 0]})
    out = table_from_pandas_keeping_source_types(
        frame, source, {"c"}, arrow_columns=store.take_arrow_columns("t", source, frame.columns)
    )
    assert out.column_names == ["c", "z", "d"]
    assert out.schema.field("z").type == pa.list_(pa.int32())
    assert out.column("z").to_pylist() == [[1], [2], None]


def test_n8_a_field_only_entry_for_a_column_the_frame_lacks_is_discarded() -> None:
    frame = pd.DataFrame({"d": [0, 0, 0]})
    out = table_from_pandas_keeping_source_types(
        frame,
        _SOURCE,
        {"c"},
        arrow_columns={
            "c": ProvenType(pa.field("c", pa.list_(pa.int32()))),
            "q": ProvenType(pa.field("q", pa.list_(pa.int8()))),
        },
    )
    assert out.column_names == ["c", "d"]
    assert out.column("c").to_pylist() == [[5], [6], [7]]


def test_n8_a_field_only_entry_is_row_checked_against_the_frame() -> None:
    frame = pd.DataFrame({"c": pd.Series([[1], [2]], dtype=object), "d": [0, 0]})
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(
            frame, _SOURCE, set(), arrow_columns={"c": ProvenType(pa.field("c", _PROOF.type))}
        )
    assert exc.value.code == "output_assembly_rows_changed"
    assert "2 rows" in str(exc.value) and "3" in str(exc.value)


def test_n8_a_field_only_entry_collides_with_the_python_half() -> None:
    frame = _frame([[1], [2], [3]])
    python_half = pa.table({"c": pa.array([[1], [2], [3]], pa.list_(pa.int32()))})
    with pytest.raises(ExecutionError) as exc:
        table_from_pandas_keeping_source_types(
            frame,
            _SOURCE,
            {"d"},
            arrow_columns={"c": ProvenType(pa.field("c", _PROOF.type))},
            python_half=python_half,
        )
    assert exc.value.code == "output_assembly_columns_mismatch"


@pytest.mark.parametrize(
    ("proven", "cell"),
    [
        (pa.list_(pa.int32()), [1.5]),
        (pa.list_(pa.int32()), [2.0]),
        (pa.list_(pa.int32()), [True]),
        (pa.list_(pa.int32()), [2**31]),
        (pa.list_(pa.uint64()), [2**64]),
        (pa.list_(pa.uint64()), [-1]),
        (pa.list_(pa.int8()), [np.float64("nan")]),
        (pa.list_(pa.int32()), [_TEXT]),
    ],
    ids=[
        "fraction",
        "whole_float",
        "bool",
        "narrow_over",
        "u64_over",
        "u64_negative",
        "nan",
        "text",
    ],
)
def test_n8_a_cell_the_proven_type_cannot_hold_is_refused_with_no_value(
    proven: pa.DataType, cell: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _nodes(pa.chunked_array([pa.nulls(3, proven)]), _READS["named_read"])
    entered: list[Any] = []
    real = _typed.pa.array

    class _Pa:
        def array(self, *args: Any, **kwargs: Any) -> pa.Array:
            entered.append(args)
            return real(*args, **kwargs)

        def __getattr__(self, name: str) -> Any:
            return getattr(pa, name)

    monkeypatch.setattr(_typed, "pa", _Pa())
    with pytest.raises(ExecutionError) as exc:
        _assemble(store, _frame([cell, [1], None]))
    assert (exc.value.code, exc.value.column) == ("masked_output_not_convertible", "c")
    assert entered == []
    assert str(cell[0]) not in str(exc.value)
    assert _TEXT not in "".join(traceback.format_exception(exc.value))
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_n8_an_arrow_failure_on_valid_cells_reaches_the_public_reason_without_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = "-".join(["zq", "runtime", "marker"])

    class _Pa:
        def array(self, *args: Any, **kwargs: Any) -> pa.Array:
            raise pa.ArrowInvalid(f"cannot convert {marker}")

        def __getattr__(self, name: str) -> Any:
            return getattr(pa, name)

    monkeypatch.setattr(_typed, "pa", _Pa())
    store = _nodes(_PROOF, _READS["named_read"])
    with pytest.raises(ExecutionError) as exc:
        _assemble(store, _frame([[1], [2], [3]]))
    assert (exc.value.code, exc.value.column) == ("masked_output_not_convertible", "c")
    assert marker not in str(exc.value) + "".join(traceback.format_exception(exc.value))
    assert exc.value.__cause__ is None and exc.value.__context__ is None


# The Arrow-backed path


class _Spy:
    def __init__(self, real: Any) -> None:
        self.real, self.calls = real, 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        return self.real(*args, **kwargs)


def _arrow_series(values: list[Any], arrow_type: pa.DataType) -> pd.Series:
    return pd.Series(pd.arrays.ArrowExtensionArray(pa.array(values, arrow_type)))


def test_n8_a_current_array_of_the_same_type_is_taken_with_no_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = _Spy(source_types.typed_cells)
    monkeypatch.setattr(source_types, "typed_cells", spy)
    store = _nodes(_PROOF, _READS["named_read"])
    frame = pd.DataFrame({"c": _arrow_series([[9], None, [8, None]], _PROOF.type), "d": [0] * 3})
    out = _assemble(store, frame)
    assert spy.calls == 0
    assert out.schema.field("c").type == pa.list_(pa.int32())
    assert out.column("c").to_pylist() == [[9], None, [8, None]]


def test_n8_child_metadata_on_the_proof_and_on_the_current_cells_never_reaches_the_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marked = pa.list_(pa.field("item", pa.int32(), metadata={b"k": b"zq-meta"}))
    clean = pa.list_(pa.int32())
    spy = _Spy(source_types.typed_cells)
    monkeypatch.setattr(source_types, "typed_cells", spy)
    store = _nodes(pa.chunked_array([pa.array([[1], [2], [3]], marked)]), _READS["named_read"])
    frame = pd.DataFrame({"c": _arrow_series([[9], None, [8, None]], marked), "d": [0] * 3})
    out = _assemble(store, frame)
    column = out.column("c")
    assert spy.calls == 1
    assert column.to_pylist() == [[9], None, [8, None]]
    assert out.schema.field("c").type.equals(clean, check_metadata=True)
    assert all(chunk.type.equals(clean, check_metadata=True) for chunk in column.chunks)
    assert out.schema.field("c").metadata in (None, {})


def test_n8_an_arrow_array_of_another_width_is_rebuilt_from_its_own_values() -> None:
    store = _nodes(_PROOF, _READS["named_read"])
    frame = pd.DataFrame({"c": _arrow_series([[9], None, [2**40]], pa.list_(pa.int64())), "d": 0})
    with pytest.raises(ExecutionError):
        _assemble(store, frame)
    ok = pd.DataFrame({"c": _arrow_series([[9], None, [70000]], pa.list_(pa.int64())), "d": 0})
    out = _assemble(_nodes(_PROOF, _READS["named_read"]), ok)
    assert out.schema.field("c").type == pa.list_(pa.int32())
    assert out.column("c").to_pylist() == [[9], None, [70000]]


# The public job


_FORMULA = {
    "name": "c",
    "strategy": "formula",
    "provider_config": {"formula": "[7]"},
    "when": "g == 2",
}
_READER = {
    "name": "d",
    "strategy": "derived",
    "when": "g < 0",
    "provider_config": {"expression": 'concat(c, "!")'},
}
_PASS = {"name": "g", "strategy": "passthrough"}


def _source(values: list[Any], arrow_type: pa.DataType) -> pa.Table:
    return pa.table(
        {
            "c": pa.array(values, arrow_type),
            "g": list(range(1, len(values) + 1)),
            "d": [0] * len(values),
        }
    )


def test_n8_characterization_a_signed_int64_beside_a_null_was_already_exact_on_main(
    tmp_path: Path,
) -> None:
    # Measured on 34210f9bc: E2's read keeps these cells as exact Python ints, and inference
    # delivers `int64`, so the retained type changes nothing here. This pins that it stays true.
    source = _source([[2**53 + 1, None], [5], None], pa.list_(pa.int64()))
    out = _run_two(tmp_path, source, [_FORMULA, _PASS, _READER]).column("c")
    assert out.type == pa.list_(pa.int64())
    assert out.to_pylist() == [[2**53 + 1, None], [7], None]


def test_n8_a_narrow_list_keeps_its_width_through_a_later_reader(tmp_path: Path) -> None:
    source = _source([[1, None], [5], None], pa.list_(pa.int32()))
    out = _run_two(tmp_path, source, [_FORMULA, _PASS, _READER]).column("c")
    assert out.type == pa.list_(pa.int32())
    assert out.to_pylist() == [[1, None], [7], None]


def test_n8_the_same_job_twice_delivers_the_same_table(tmp_path: Path) -> None:
    source = _source([[U64, None], [5], None], pa.list_(pa.uint64()))
    first = _run_two(tmp_path / "one", source, [_FORMULA, _PASS, _READER])
    second = _run_two(tmp_path / "two", source, [_FORMULA, _PASS, _READER])
    assert first.schema.equals(second.schema, check_metadata=True)
    assert first.equals(second, check_metadata=True)
    assert first.column("c").to_pylist() == [[U64, None], [7], None]
    assert first.column("c").type == pa.list_(pa.uint64())
