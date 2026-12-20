"""TYPE-ROUNDTRIP S1: the per-run exact-output store (AT-6, AT-7, AT-8 unit cells, AT-23).

A recorded gather survives only while no later node rewrites or reads the column, and only a
scalar node on its own table at its own row count may record one.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._runner import WorkNode, build_work_list
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from decoy_engine.execution.work_order import exact_outputs
from decoy_engine.execution.work_order.exact_outputs import (
    ExactColumn,
    ExactOutputs,
    ProvenType,
    record_gather,
    record_proven_column,
)
from decoy_engine.execution.work_order.operations import ResolvedOperation, resolve_operation
from decoy_engine.plan import GroupSeed
from tests.unit.execution.when import _write_support as ws

NONE: frozenset[str] = frozenset()
IDX = np.array([2, 0, 1], dtype=np.int64)
SOURCE = pa.table({"c": [10, 20, 30], "d": [1, 2, 3]})


def op(
    *,
    table: str = "t",
    kind: str = "scalar",
    writes: frozenset[str] = NONE,
    wildcard: bool = False,
    named_reads: frozenset[str] = NONE,
    reads_unknown: bool = False,
) -> ResolvedOperation:
    node = SimpleNamespace(table=table, key=(table, ("x",)), columns=tuple(writes))
    return ResolvedOperation(
        node,  # type: ignore[arg-type]
        kind,  # type: ignore[arg-type]
        writes,
        wildcard,
        False,
        False,
        NONE,
        NONE,
        False,
        reads_unknown,
        named_reads,
    )


def shuffle_c(store: ExactOutputs, table: str = "t", n: int = 3) -> None:
    """A scalar node writing `c`, as the shuffle handler's dispatch is."""
    store.begin_node(op(table=table, writes=frozenset({"c"})), n)
    store.gather(table, "c", IDX)
    store.end_node()


FRAME = ("c", "d", "z")  # the source's columns and a created target `z`, all present


def resolved(
    store: ExactOutputs, table: str = "t", frame: tuple[str, ...] = FRAME
) -> dict[str, Any]:
    return store.take_arrow_columns(table, SOURCE, frame)


def nothing(store: ExactOutputs) -> None:
    """No table holds a recorded output, whichever table a mutated store would key it under."""
    assert [resolved(store, t) for t in ("t", "u", "other")] == [{}, {}, {}]


def test_a_recorded_gather_resolves_to_the_taken_source_column() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    got = resolved(store)
    assert list(got) == ["c"]
    assert got["c"].field.equals(SOURCE.schema.field("c"))
    assert got["c"].array.to_pylist() == [30, 10, 20]


# AT-6 a later writer drops the output (F1, F1b, F11)


def test_at6a_a_later_node_writing_the_column_drops_the_output() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.end_node()
    assert resolved(store) == {}


def test_at6b_a_later_wildcard_node_drops_every_output_of_its_table() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(writes=frozenset({"d"}), wildcard=True), 3)
    store.end_node()
    assert resolved(store) == {}


def test_at6b_a_wildcard_node_on_another_table_keeps_the_output() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(table="u", writes=frozenset({"d"}), wildcard=True), 3)
    store.end_node()
    assert list(resolved(store)) == ["c"]


def test_at6c_take_arrow_columns_pops_the_tables_entries() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    assert list(resolved(store)) == ["c"]
    assert resolved(store) == {}


# F7e named reads drop a gather, a write does not need to name it


def test_a_later_node_naming_the_column_drops_the_output() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(writes=frozenset({"d"}), named_reads=frozenset({"c"})), 3)
    store.end_node()
    assert resolved(store) == {}


def test_a_later_node_with_unknown_reads_drops_every_output_of_the_table() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(writes=frozenset({"d"}), reads_unknown=True), 3)
    store.end_node()
    assert resolved(store) == {}


def test_a_later_node_reading_another_column_keeps_the_output() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    store.begin_node(op(writes=frozenset({"d"}), named_reads=frozenset({"e"})), 3)
    store.end_node()
    assert list(resolved(store)) == ["c"]


# AT-7 an earlier writer blocks a gather (F2)


def test_at7a_a_column_an_earlier_node_wrote_takes_no_gather() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.end_node()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.gather("t", "c", IDX)
    store.end_node()
    assert resolved(store) == {}


def test_at7a2_a_table_an_earlier_wildcard_node_wrote_takes_no_gather() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"d"}), wildcard=True), 3)
    store.end_node()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.gather("t", "c", IDX)
    store.end_node()
    assert resolved(store) == {}


# AT-8 unit cells: one condition each. The store reads a fresh instance per cell.


def open_c(store: ExactOutputs, **kw: Any) -> None:
    store.begin_node(op(writes=frozenset({"c"}), **kw), 3)


def ctx_for(store: ExactOutputs | None, **kw: Any) -> SimpleNamespace:
    base: dict[str, Any] = {
        "current_table": "t",
        "gate_positions": None,
        "nested_outer_column": "",
    }
    if store is not None:
        base["exact_outputs"] = store
    return SimpleNamespace(**{**base, **kw})


def test_at8_a_plain_call_records() -> None:
    store = ExactOutputs()
    open_c(store)
    record_gather(ctx_for(store), "c", IDX)
    store.end_node()
    assert list(resolved(store)) == ["c"]


@pytest.mark.parametrize(
    "ctx_kw",
    [
        {"gate_positions": np.array([0, 1])},
        {"nested_outer_column": "outer"},
        {"current_table": "other"},
    ],
    ids=["gated", "nested", "other_current_table"],
)
def test_at8_a_call_the_context_marks_records_nothing(ctx_kw: dict[str, Any]) -> None:
    store = ExactOutputs()
    open_c(store)
    record_gather(ctx_for(store, **ctx_kw), "c", IDX)
    store.end_node()
    nothing(store)


def test_at8_a_column_outside_the_write_set_records_nothing() -> None:
    store = ExactOutputs()
    open_c(store)
    record_gather(ctx_for(store), "d", IDX)
    store.end_node()
    nothing(store)


def test_at8_no_open_node_records_nothing() -> None:
    store = ExactOutputs()
    record_gather(ctx_for(store), "c", IDX)
    nothing(store)


@pytest.mark.parametrize("kind", ["fk", "composite", "passthrough"])
def test_at8_a_node_that_is_not_scalar_records_nothing(kind: str) -> None:
    store = ExactOutputs()
    store.begin_node(op(kind=kind, writes=frozenset({"c"})), 3)
    record_gather(ctx_for(store), "c", IDX)
    store.end_node()
    nothing(store)


def test_at8_a_node_on_another_table_than_the_context_records_nothing() -> None:
    store = ExactOutputs()
    store.begin_node(op(table="u", writes=frozenset({"c"})), 3)
    record_gather(ctx_for(store, current_table="t"), "c", IDX)
    store.end_node()
    assert resolved(store, "u") == {}
    assert resolved(store, "t") == {}


def test_at8_a_length_one_short_of_the_node_rows_records_nothing() -> None:
    store = ExactOutputs()
    open_c(store)
    record_gather(ctx_for(store), "c", IDX[:2])
    store.end_node()
    nothing(store)


def test_at8_a_context_with_no_store_attribute_does_nothing() -> None:
    record_gather(ctx_for(None), "c", IDX)
    record_gather(SimpleNamespace(exact_outputs=None), "c", IDX)


# A gated write of a nested column records the complete column it proved

PROOF = pa.chunked_array([pa.array([[1, None], [2], [3]], pa.list_(pa.int64()))])


def prove_c(store: ExactOutputs, column: str = "c", table: str = "t", proof: Any = PROOF) -> None:
    """A scalar node writing `column`, as a gated nested write's dispatch is."""
    store.begin_node(op(table=table, writes=frozenset({column})), 3)
    store.record_column(table, column, proof)
    store.end_node()


def test_a_proven_column_resolves_as_it_is_even_for_a_created_target() -> None:
    store = ExactOutputs()
    prove_c(store, "z")
    got = resolved(store)
    assert list(got) == ["z"]
    assert isinstance(got["z"], ExactColumn)
    assert got["z"].array is PROOF
    assert got["z"].field.equals(pa.field("z", PROOF.type))


def test_a_proven_column_beside_a_source_column_resolves_without_the_source() -> None:
    store = ExactOutputs()
    prove_c(store)
    assert resolved(store)["c"].array is PROOF


def test_an_unrelated_node_keeps_a_proven_column() -> None:
    store = ExactOutputs()
    prove_c(store)
    store.begin_node(op(writes=frozenset({"d"}), named_reads=frozenset({"e"})), 3)
    store.end_node()
    assert list(resolved(store)) == ["c"]


# A proof is consumed against the final frame: it never restores a column the frame lost

_LIST = pa.list_(pa.int64())
_TWO = pa.chunked_array([pa.array([[1, None], [2]], _LIST)])
_NESTED_SOURCE = pa.table({"c": pa.array([[5], [6]], _LIST), "g": [1, 2]})


def _prove_two(store: ExactOutputs, column: str = "c") -> None:
    store.begin_node(op(writes=frozenset({column})), 2)
    store.record_column("t", column, _TWO)
    store.end_node()


def _assemble(store: ExactOutputs, frame: pd.DataFrame) -> pa.Table:
    """The store-to-assembler handoff, as both production callers make it."""
    return table_from_pandas_keeping_source_types(
        frame,
        _NESTED_SOURCE,
        {"g"},
        arrow_columns=store.take_arrow_columns("t", _NESTED_SOURCE, frame.columns),
    )


def test_a_proof_for_a_source_field_the_frame_lost_reaches_the_columns_mismatch() -> None:
    store = ExactOutputs()
    _prove_two(store)
    with pytest.raises(ExecutionError) as exc:
        _assemble(store, pd.DataFrame({"g": [1, 2]}))
    assert exc.value.code == "output_assembly_columns_mismatch"
    # The discarded proof was consumed: a later take finds nothing for `c`.
    assert store.take_arrow_columns("t", _NESTED_SOURCE, ["c", "g"]) == {}


def test_a_proof_for_a_source_field_the_frame_holds_is_published() -> None:
    store = ExactOutputs()
    _prove_two(store)
    frame = pd.DataFrame({"c": pd.Series([[9], [9]], dtype=object), "g": [1, 2]})
    out = _assemble(store, frame)
    assert (out.schema.field("c").type, out.column("c").to_pylist()) == (_LIST, [[1, None], [2]])
    assert store.take_arrow_columns("t", _NESTED_SOURCE, ["c", "g"]) == {}


def test_a_gather_for_a_flat_source_field_the_frame_lost_still_resolves_by_provenance() -> None:
    store = ExactOutputs()
    shuffle_c(store)
    got = resolved(store, frame=("d",))
    assert got["c"].array.to_pylist() == [30, 10, 20]


def test_a_created_gated_target_resolves_when_present_and_is_discarded_when_absent() -> None:
    present, absent = ExactOutputs(), ExactOutputs()
    prove_c(present, "z")
    prove_c(absent, "z")
    assert list(resolved(present, frame=("c", "z"))) == ["z"]
    assert resolved(absent, frame=("c",)) == {}
    assert resolved(absent) == {}  # consumed once, not kept for a later take


@pytest.mark.parametrize(
    ("later", "kept"),
    [
        ({"writes": frozenset({"c"})}, False),
        ({"writes": frozenset({"d"}), "named_reads": frozenset({"c"})}, True),
        ({"writes": frozenset({"d"}), "reads_unknown": True}, True),
        ({"writes": frozenset({"d"}), "wildcard": True}, False),
    ],
    ids=["same_column_write", "same_column_read", "unknown_read", "table_wide"],
)
def test_a_later_node_drops_a_proven_column(later: dict[str, Any], kept: bool) -> None:
    # A read keeps the proven type only (EXACT-PRODUCED-INTS E3); a write or a wildcard drops it.
    store = ExactOutputs()
    prove_c(store)
    store.begin_node(op(**later), 3)
    store.end_node()
    got = resolved(store)
    assert (list(got), [type(v) for v in got.values()]) == (
        (["c"], [ProvenType]) if kept else ([], [])
    )


def test_a_proven_column_is_consumed_once() -> None:
    store = ExactOutputs()
    prove_c(store)
    assert list(resolved(store)) == ["c"]
    assert resolved(store) == {}


def test_a_rewrite_leaves_only_the_replacement_proof() -> None:
    store = ExactOutputs()
    prove_c(store)
    again = pa.chunked_array([pa.array([[9], [8], [7]], pa.list_(pa.int64()))])
    prove_c(store, proof=again)
    assert resolved(store)["c"].array is again


def test_a_fresh_proof_after_an_earlier_write_is_kept_unlike_a_gather() -> None:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), 3)
    store.end_node()
    prove_c(store)
    assert list(resolved(store)) == ["c"]


@pytest.mark.parametrize(
    "ctx_kw",
    [
        {"gate_positions": np.array([0, 1])},
        {"nested_outer_column": "outer"},
        {"current_table": "other"},
    ],
    ids=["gated", "nested", "other_current_table"],
)
def test_a_call_the_context_marks_records_no_proof(ctx_kw: dict[str, Any]) -> None:
    store = ExactOutputs()
    open_c(store)
    record_proven_column(ctx_for(store, **ctx_kw), "c", PROOF)
    store.end_node()
    nothing(store)


def test_a_plain_call_records_a_proof() -> None:
    store = ExactOutputs()
    open_c(store)
    record_proven_column(ctx_for(store), "c", PROOF)
    store.end_node()
    assert list(resolved(store)) == ["c"]


def test_a_proof_outside_the_write_set_or_short_of_the_rows_is_not_recorded() -> None:
    store = ExactOutputs()
    open_c(store)
    record_proven_column(ctx_for(store), "d", PROOF)
    record_proven_column(ctx_for(store), "c", PROOF.slice(0, 2))
    store.end_node()
    nothing(store)


@pytest.mark.parametrize("kind", ["fk", "composite", "passthrough"])
def test_a_node_that_is_not_scalar_records_no_proof(kind: str) -> None:
    store = ExactOutputs()
    store.begin_node(op(kind=kind, writes=frozenset({"c"})), 3)
    record_proven_column(ctx_for(store), "c", PROOF)
    store.end_node()
    nothing(store)


def test_no_open_node_records_no_proof_and_no_store_does_nothing() -> None:
    store = ExactOutputs()
    record_proven_column(ctx_for(store), "c", PROOF)
    nothing(store)
    record_proven_column(ctx_for(None), "c", PROOF)


# AT-23 named_reads resolution


def _resolve(per_column: list[tuple[str, Any]], graph: Any = ws.NO_GRAPH) -> dict[str, Any]:
    nodes = build_work_list(ws.plan(per_column), ws.REG)
    return {n.columns[0]: resolve_operation(n, graph) for n in nodes}


def test_at23_named_reads_is_a_required_field_before_fk_edges() -> None:
    fields = dataclasses.fields(ResolvedOperation)
    names = [f.name for f in fields]
    assert names.index("named_reads") == names.index("fk_edges") - 1
    assert fields[names.index("named_reads")].default is dataclasses.MISSING


def test_at23_a_scalar_names_its_expression_and_its_when_columns() -> None:
    ops = _resolve([("d", ws.derived("concat(a, 1)", when='b == "x"'))])
    assert ops["d"].named_reads >= {"a", "b"}


def test_at23_a_date_shift_names_its_group_anchor() -> None:
    cfg = (("group_by", "g"),)
    ops = _resolve([("when_col", ws.seed("date_shift", provider_config=cfg))])
    assert "g" in ops["when_col"].named_reads


def test_at23_an_fk_node_names_its_own_columns() -> None:
    ops = _resolve([("ck", ws.seed("redact"))], ws.fk_graph("pk", "ck"))
    assert ops["ck"].kind == "fk"
    assert ops["ck"].named_reads == frozenset({"ck"})


def test_at23_a_composite_with_no_entry_names_its_own_columns() -> None:
    node = WorkNode(
        "t", ("x", "y"), "composite_fk_group", "faker", None, GroupSeed("nm", ("x", "y"))
    )
    assert resolve_operation(node, ws.NO_GRAPH).named_reads == frozenset({"x", "y"})


# Allowlist: only flat types are gathered; everything else keeps the frame path.


class _Ext(pa.ExtensionType):
    def __init__(self) -> None:
        super().__init__(pa.int64(), "test.exact_outputs_ext")

    def __arrow_ext_serialize__(self) -> bytes:
        return b""

    @classmethod
    def __arrow_ext_deserialize__(cls, storage_type: pa.DataType, serialized: bytes) -> _Ext:
        return cls()


FLAT = [
    pa.bool_(), pa.int8(), pa.int64(), pa.uint64(), pa.float16(), pa.float32(), pa.float64(),
    pa.decimal128(12, 2), pa.decimal256(40, 4), pa.date32(), pa.date64(), pa.time32("s"),
    pa.time64("ns"), pa.timestamp("ns"), pa.timestamp("ms", tz="UTC"), pa.duration("us"),
    pa.string(), pa.large_string(), pa.binary(), pa.large_binary(), pa.binary(4),
]  # fmt: skip
NESTED = [
    pa.struct([("a", pa.int16())]), pa.list_(pa.int64()), pa.large_list(pa.int64()),
    pa.list_view(pa.int64()), pa.list_(pa.int32(), 2), pa.map_(pa.string(), pa.int32()),
    pa.dictionary(pa.int32(), pa.string()), pa.decimal128(8, -2), pa.decimal128(4, 6),
    pa.binary(0), pa.string_view(), pa.binary_view(), _Ext(),
]  # fmt: skip


def _recorded(t: pa.DataType) -> bool:
    store = ExactOutputs()
    store.begin_node(op(writes=frozenset({"c"})), 0)
    store.gather("t", "c", np.array([], dtype=np.int64))
    store.end_node()
    empty = pa.table({"c": pa.chunked_array([], type=t)})
    return "c" in store.take_arrow_columns("t", empty, empty.column_names)


@pytest.mark.parametrize("t", FLAT, ids=str)
def test_a_flat_type_is_gathered(t: pa.DataType) -> None:
    assert _recorded(t)


@pytest.mark.parametrize("t", NESTED, ids=str)
def test_a_type_outside_the_allowlist_records_nothing(t: pa.DataType) -> None:
    assert not _recorded(t)


def test_a_32_bit_offset_column_at_the_byte_limit_records_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.execution.work_order import exact_outputs

    source = pa.table({"c": pa.chunked_array([["aaaa", "bbbb"], ["cccc", "dddd"]])})
    for limit, want in ((2**31 - 1, True), (16, False)):
        monkeypatch.setattr(exact_outputs, "MAX_32BIT_VALUE_BYTES", limit)
        store = ExactOutputs()  # a used store refuses on its written set, which hides the limit
        store.begin_node(op(writes=frozenset({"c"})), 4)
        store.gather("t", "c", np.arange(4, dtype=np.int64))
        store.end_node()
        assert ("c" in store.take_arrow_columns("t", source, source.column_names)) is want


@pytest.mark.parametrize(
    ("ctx", "want"),
    [
        (SimpleNamespace(gate_positions=None, nested_outer_column=""), True),
        (SimpleNamespace(gate_positions=np.array([0]), nested_outer_column=""), False),
        (SimpleNamespace(gate_positions=None, nested_outer_column="outer"), False),
        (SimpleNamespace(), True),
    ],
    ids=["whole", "gated", "nested", "bare"],
)
def test_writes_whole_column_reads_the_gate_and_the_nesting(ctx: Any, want: bool) -> None:
    assert exact_outputs.writes_whole_column(ctx) is want


@pytest.mark.parametrize(
    ("ctx", "want"),
    [
        (SimpleNamespace(nested_outer_column=""), False),
        (SimpleNamespace(nested_outer_column="outer"), True),
        (SimpleNamespace(gate_positions=np.array([0]), nested_outer_column=""), False),
        (SimpleNamespace(), False),
    ],
    ids=["whole", "nested", "gated", "bare"],
)
def test_is_nested_child_reads_only_the_nesting(ctx: Any, want: bool) -> None:
    assert exact_outputs.is_nested_child(ctx) is want
