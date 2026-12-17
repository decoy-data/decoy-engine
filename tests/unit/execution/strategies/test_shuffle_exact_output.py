"""TYPE-ROUNDTRIP S1: `shuffle` writes the source type and exact values on the pandas routes
(AT-2 to AT-5, AT-10, AT-14, AT-19).

Row order is pinned against a permutation this file builds from the determinism provider, so a
gather that uses the inverse permutation, a second draw or Arrow validity instead of the frame's
missing mask is red.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution._strategies._shuffle import ShuffleStrategyHandler
from decoy_engine.quarantine import apply_quarantine
from decoy_engine.safe_output import output_table
from decoy_engine.validators._types import ValidationReport
from tests.unit.execution.strategies import _shuffle_exact_support as sup

ROUTES = ["full", "sequential"]
# Nested types are outside the gather allowlist, so they keep today's re-inferred output.
NESTED_TODAY = {"c_struct", "c_list_null"}


def _published(source: pa.Array, got: pa.ChunkedArray, indices: np.ndarray[Any, Any]) -> None:
    """`got` is the source column taken by `indices`, under the source type (O3 for text)."""
    want = sup.as_published(pa.chunked_array([source])).take(pa.array(indices))
    if pa.types.is_dictionary(source.type):
        want = want.cast(pa.string())
    assert got.type == want.type
    assert sup.reprs(got) == sup.reprs(want)
    got.validate(full=True)


# AT-2 every matrix type, with and without a null, both routes


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("with_null", [False, True], ids=["nonull", "null"])
@pytest.mark.parametrize("name", list(sup.SOURCE_TYPES))
def test_at2_every_type_keeps_its_type_and_row_order(
    name: str, with_null: bool, route: str
) -> None:
    column = sup.typed_column(name, with_null)
    out = sup.run_one(sup.table_of(column), route)
    if name in NESTED_TODAY:  # outside the gather allowlist: today's frame path
        assert out.num_rows == len(column)
    else:
        _published(column, out.column("c"), sup.expected_indices(column))
    out.validate(full=True)


@pytest.mark.parametrize("route", ROUTES)
def test_at2_a_fixed_int_cell_pins_the_permutation_direction(route: str) -> None:
    column = pa.array([2**53 + 1, *range(100, 111), None], pa.int64())
    expected = sup.expected_indices(column)
    # The cell shows a wrong direction only if the order is not its own inverse or a second draw.
    assert not np.array_equal(expected, sup.inverse_indices(column))
    assert not np.array_equal(expected, sup.second_draw_indices(column))
    out = sup.run_one(sup.table_of(column), route)
    assert out.column("c").type == pa.int64()
    assert out.column("c").to_pylist() == column.take(pa.array(expected)).to_pylist()


@pytest.mark.parametrize("route", ROUTES)
def test_at2_a_list_of_struct_keeps_its_type_and_validates(route: str) -> None:
    t = pa.list_(pa.struct([("a", pa.int64()), ("n", pa.null())]))
    two = [{"a": 1, "n": None}, {"a": 2, "n": None}]
    column = pa.array([two, [{"a": 3, "n": None}]], t)
    out = sup.run_one(sup.table_of(column), route)
    got = out.column("c")
    assert got.chunks and all(ch.type.equals(t, check_metadata=True) for ch in got.chunks)
    got.validate(full=True)
    out.validate(full=True)
    assert got.take(pa.array([0, 1])).to_pylist() == got.to_pylist()
    _published(column, got, sup.expected_indices(column))


# AT-3 the permutation does not change


@pytest.mark.parametrize("route", ROUTES)
def test_at3_published_order_equals_the_handler_frame_order(route: str) -> None:
    values = [f"zq-str-{i}-xx" for i in range(12)]
    column = pa.array([*values[:5], None, *values[5:]], pa.string())
    ctx = SimpleNamespace(mask_key=sup.mask_key(), current_table="T")
    frame = pd.DataFrame({"c": column.to_pandas()})
    done, _ = ShuffleStrategyHandler().run(frame, "c", sup.shuffle_seed(), ctx)  # type: ignore[arg-type]
    frame_order = [None if pd.isna(v) else v for v in done["c"]]
    out = sup.run_one(sup.table_of(column), route)
    assert out.column("c").to_pylist() == frame_order


# AT-4 big integers and narrow ints


def _exact_case(values: list[Any], t: pa.DataType, route: str) -> None:
    column = pa.array(values, t)
    out = sup.run_one(sup.table_of(column), route)
    got = out.column("c")
    assert got.type == t
    assert sorted(map(repr, got.to_pylist())) == sorted(map(repr, values))
    for i, v in enumerate(values):
        if v is None:
            assert got[i].as_py() is None


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("values", "t"),
    [
        ([2**53 + 1, 2**53 + 3, None], pa.int64()),
        ([2**64 - 1, 1, None], pa.uint64()),
        ([2**63 + 5, 1, 2], pa.uint64()),
        ([2**64 - 1, 2**63 + 5, 3, 4], pa.uint64()),
        ([7, 8, 9], pa.int32()),
        ([7, None, 9], pa.int32()),
        ([-3, 4, 5], pa.int8()),
        ([-3, None, 5], pa.int8()),
    ],
    ids=["i64_null", "u64_null", "u64_big_nonull", "u64_max", "i32", "i32_null", "i8", "i8_null"],
)
def test_at4_big_ints_and_narrow_ints_keep_type_and_values(
    values: list[Any], t: pa.DataType, route: str
) -> None:
    _exact_case(values, t, route)


# AT-5 decimal and temporal types (list and struct are outside the gather allowlist)


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "column",
    [
        pa.array(
            [sup._D("12345678.1234567890"), None, sup._D("-1.5"), sup._D("2.25")],
            pa.decimal128(38, 10),
        ),
        pa.array(
            [sup._D("1.5000"), None, sup._D("2.2500"), sup._D("3.1250")], pa.decimal256(40, 4)
        ),
        pa.array(
            [
                pd.Timestamp("2021-03-07 03:04:05.123456789"),
                None,
                pd.Timestamp("1996-09-28 06:07:08.987654321"),
                pd.Timestamp("2014-09-10 09:10:11.000000001"),
            ],
            pa.timestamp("ns"),
        ),
    ],
    ids=["dec128", "dec256", "ts_ns"],
)
def test_at5_decimal_and_temporal_types_are_exact(column: pa.Array, route: str) -> None:
    out = sup.run_one(sup.table_of(column), route)
    _published(column, out.column("c"), sup.expected_indices(column))


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "column",
    [
        pa.array([[2**53 + 1, None], [1], None, [2, 3]], pa.list_(pa.int64())),
        pa.array([{"a": 1}, None, {"a": 3}, {"a": None}], pa.struct([("a", pa.int16())])),
    ],
    ids=["list_i64", "struct_i16"],
)
def test_at5_nested_types_keep_todays_path_and_validate(column: pa.Array, route: str) -> None:
    out = sup.run_one(sup.table_of(column), route)
    assert out.num_rows == len(column)
    out.validate(full=True)


# AT-10 read-back through Parquet


@pytest.mark.parametrize("name", list(sup.SOURCE_TYPES))
@pytest.mark.parametrize("with_null", [False, True], ids=["nonull", "null"])
def test_at10_every_output_reads_back_through_parquet(
    name: str, with_null: bool, tmp_path: Path
) -> None:
    out = sup.run_one(sup.table_of(sup.typed_column(name, with_null)), "full")
    path = tmp_path / "out.parquet"
    pq.write_table(output_table(out), path)
    back = pq.read_table(path)
    back.to_pandas()
    want = out.schema.field("c").type
    want = pa.date32() if pa.types.is_date64(want) else want
    assert back.schema.field("c").type == want


# AT-14 a gated shuffle writes the retained integer type


@pytest.mark.parametrize("route", ROUTES)
def test_at14_a_gated_shuffle_keeps_the_integer_type(route: str) -> None:
    out = sup.run(sup.gated_job(), route).outputs["T"]
    assert str(out.schema.field("c").type) == PIN_GATED_TYPE
    assert [repr(v) for v in out.column("c").to_pylist()] == PIN_GATED_VALUES


PIN_GATED_TYPE = "int64"
PIN_GATED_VALUES = ["9007199254740993", "11", "None", "17", "7", "5", "19", "13"]


# AT-19 a dictionary keeps today's path


def _dictionary_cases() -> dict[str, pa.Array]:
    ordered = pa.DictionaryArray.from_arrays(
        pa.array([0, 1, 0, 1, 1, 0, None, 1], pa.int32()), pa.array(["low", "high"]), ordered=True
    )
    nested = pa.array(
        [["a", "b"], ["c"], None, ["d"], ["e", "f"], ["g"]],
        pa.list_(pa.dictionary(pa.int32(), pa.string())),
    )
    canary = pa.array(
        ["zq-keep-1", "zq-canary-row", "zq-keep-2", "zq-keep-3", "zq-keep-4", "zq-keep-5"]
    ).dictionary_encode()
    return {"ordered": ordered, "nested": nested, "canary": canary}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("name", ["ordered", "nested", "canary"])
def test_at19_a_dictionary_column_keeps_todays_path(name: str, route: str) -> None:
    column = _dictionary_cases()[name]
    out = sup.run_one(sup.table_of(column), route)
    got = out.column("c")
    assert not sup.holds_dictionary(got.type)
    assert (
        str(got.type)
        == {"ordered": "string", "nested": PIN_NESTED_DICT_TYPE, "canary": "string"}[name]
    )
    want = column.take(pa.array(sup.expected_indices(column))).to_pylist()
    assert got.to_pylist() == want


@pytest.mark.parametrize("route", ROUTES)
def test_at19_a_removed_row_leaves_no_dictionary_entry(route: str, tmp_path: Path) -> None:
    from decoy_engine.execution._row_errors import RowErrorRecord

    column = _dictionary_cases()["canary"]
    out = sup.run_one(sup.table_of(column), route)
    where = out.column("c").to_pylist().index("zq-canary-row")
    record = RowErrorRecord(
        table="T", column="c", row_index=where, trigger="mask_error", reason="x"
    )
    cfg = {"enabled": True, "output_path": str(tmp_path / "q.jsonl"), "triggers": ["mask_error"]}
    report = ValidationReport(passed=True, validators_run=(), findings=(), elapsed_ms=0.0)
    kept, _ = apply_quarantine({"T": out}, report, cfg, row_errors=(record,))
    left = kept["T"].column("c")
    assert not sup.holds_dictionary(left.type)
    assert "zq-canary-row" not in left.to_pylist()


PIN_NESTED_DICT_TYPE = "list<item: string>"


# Types the gather does not handle keep today's path (struct, view, fixed_size_list, big text)


def _hidden_child_struct() -> pa.Array:
    child = pa.array([1, 2, 777777, 4, 5, 6, 7, 8], pa.int64())
    mask = pa.array([False, False, True, False, False, False, False, False])
    return pa.StructArray.from_arrays([child], names=["a"], mask=mask)


@pytest.mark.parametrize("route", ROUTES)
def test_a_null_struct_parent_leaks_no_hidden_child_value(route: str) -> None:
    out = sup.run_one(sup.table_of(_hidden_child_struct()), route)
    for chunk in out.column("c").chunks:
        assert 777777 not in chunk.field(0).to_pylist()


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "make", [pa.string_view, pa.binary_view], ids=["string_view", "binary_view"]
)
def test_a_view_column_runs_and_keeps_the_shuffled_values(make: Any, route: str) -> None:
    t = make()
    values = [b"v%d" % i if t == pa.binary_view() else f"v{i}" for i in range(10)]
    column = pa.array(values, t)
    out = sup.run_one(sup.table_of(column), route)
    got = out.column("c").to_pylist()
    assert sorted(got) == sorted(values)
    assert got == [values[i] for i in sup.expected_indices(column)]


@pytest.mark.parametrize("route", ROUTES)
def test_a_nullable_fixed_size_list_writes_to_parquet(route: str, tmp_path: Path) -> None:
    column = pa.array([[i, i + 1] for i in range(8)] + [None], pa.list_(pa.int32(), 2))
    out = sup.run_one(sup.table_of(column), route)
    path = tmp_path / "fsl.parquet"
    pq.write_table(output_table(out), path)
    assert pq.read_table(path).num_rows == 9


@pytest.mark.parametrize("route", ROUTES)
def test_a_text_column_over_the_byte_limit_keeps_the_frame_path(
    route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.work_order import exact_outputs

    monkeypatch.setattr(exact_outputs, "MAX_32BIT_VALUE_BYTES", 8)
    values = [f"zq-{i:02d}-xx" for i in range(12)]
    column = pa.chunked_array([values[:6], values[6:]])
    out = sup.run_one(pa.table({"c": column}), route)
    got = out.column("c")
    assert got.type == pa.string()
    assert got.to_pylist() == [values[i] for i in sup.expected_indices(column)]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "column",
    [
        pa.array([sup._D("1E+3"), sup._D("2E+3"), None, sup._D("4E+3")], pa.decimal128(8, -2)),
        pa.array([b"", b"", None, b""], pa.binary(0)),
    ],
    ids=["negative_scale_decimal", "zero_width_binary"],
)
def test_a_type_parquet_rejects_keeps_the_frame_path_and_writes(
    column: pa.Array, route: str, tmp_path: Path
) -> None:
    out = sup.run_one(sup.table_of(column), route)
    path = tmp_path / "odd.parquet"
    pq.write_table(output_table(out), path)
    assert pq.read_table(path).num_rows == len(column)
