"""A cleared failed cell leaves none of its bytes in the table, for every column type.

A null slot can keep the old value in its buffer, and a pickle or an IPC copy carries it. A failed
position can sit in any masked column (a text mask, a date shift and a numeric strategy all keep
the source cell when they fail), so the scrub covers every type; a type it cannot reset is refused.
`blank_cells` is the one writer of that zero-then-null rule: the drain scrub and the chunked clear
both call it.
"""

from __future__ import annotations

import datetime as dt
import pickle
from decimal import Decimal
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._row_errors import blank_cells
from decoy_engine.execution.chunked._row_error_clear import clear_failed_cells

_CASES: dict[str, tuple[pa.DataType, list[Any]]] = {
    "int64": (pa.int64(), [0x1122334455667788, 0x0102030405060708]),
    "uint64": (pa.uint64(), [0xFEDCBA9876543210, 0x0102030405060708]),
    "int32": (pa.int32(), [0x11223344, 0x01020304]),
    "float64": (pa.float64(), [1234567.891, 7654321.123]),
    "float32": (pa.float32(), [1234.5, 4321.5]),
    "string": (pa.string(), ["SECRET-CELL-TEXT", "kept-neighbour"]),
    "large_string": (pa.large_string(), ["SECRET-CELL-TEXT", "kept-neighbour"]),
    "binary": (pa.binary(), [b"SECRET-CELL-BYTES", b"kept-neighbour"]),
    "decimal": (pa.decimal128(20, 2), [Decimal("123456789012.34"), Decimal("987654321098.76")]),
    "date32": (pa.date32(), [dt.date(2031, 5, 17), dt.date(1999, 1, 2)]),
    "timestamp_ns": (
        pa.timestamp("ns"),
        [dt.datetime(2031, 5, 17, 3, 4, 5), dt.datetime(1999, 1, 2, 3, 4, 5)],
    ),
    "timestamp_tz": (
        pa.timestamp("us", tz="UTC"),
        [
            dt.datetime(2031, 5, 17, 3, 4, 5, tzinfo=dt.timezone.utc),
            dt.datetime(1999, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc),
        ],
    ),
    "bool": (pa.bool_(), [True, False]),
}


def _cell_bytes(array: pa.Array) -> bytes:
    """The value bytes of one cell: its own copy's last data buffer."""
    return pa.concat_arrays([array]).buffers()[-1].to_pybytes()


def _ipc(table: pa.Table) -> bytes:
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue().to_pybytes()


@pytest.mark.parametrize("name", [n for n in _CASES if n != "bool"])
def test_the_failed_cell_bytes_are_in_neither_the_pickle_nor_the_ipc_stream(name: str) -> None:
    kind, (secret, kept) = _CASES[name][0], _CASES[name][1]
    source = pa.table({"c": pa.array([kept, secret, kept], kind)})
    needle = _cell_bytes(source.column("c").chunk(0).slice(1, 1))
    neighbour = _cell_bytes(source.column("c").chunk(0).slice(0, 1))
    assert needle != neighbour and any(needle)
    out = clear_failed_cells(source, {"c": [1]})
    assert out.column("c").to_pylist()[1] is None
    assert out.column("c").to_pylist()[0] == source.column("c").to_pylist()[0]
    assert out.schema.field("c").type == kind
    for blob in (pickle.dumps(out), _ipc(out)):
        assert needle not in blob
        assert neighbour in blob  # the check can see a value that is there


def test_a_sliced_column_is_scrubbed_too() -> None:
    kind, (secret, kept) = _CASES["int64"]
    source = pa.table({"c": pa.array([kept, secret, kept, kept], kind)}).slice(1)
    needle = _cell_bytes(source.column("c").chunk(0).slice(0, 1))
    out = clear_failed_cells(source, {"c": [0]})
    assert needle not in pickle.dumps(out) + _ipc(out)


def test_a_type_that_cannot_be_reset_is_refused_not_left_behind() -> None:
    table = pa.table({"c": pa.array([[1, 2], [3]], pa.list_(pa.int64()))})
    with pytest.raises(ExecutionError) as exc:
        clear_failed_cells(table, {"c": [0]})
    assert exc.value.code == "masked_output_not_convertible"


def _scrubbed(
    kind: pa.DataType, values: list[Any], failed_at: int = 1
) -> tuple[pa.Table, pa.Table]:
    source = pa.table({"c": pa.array(values, kind)})
    return source, clear_failed_cells(source, {"c": [failed_at]})


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        (pa.decimal128(8, 2), [Decimal("1.50"), Decimal("9999.99"), Decimal("2.25")]),
        (pa.decimal128(8, -2), [Decimal("1E+2"), Decimal("9999E+2"), Decimal("2E+2")]),
        (pa.binary(4), [b"abcd", b"WXYZ", b"efgh"]),
        (
            pa.timestamp("ns"),
            [
                dt.datetime(2020, 1, 1, 0, 0, 0, 1),
                dt.datetime(2031, 5, 17, 3, 4, 5, 7),
                dt.datetime(1999, 1, 2, 3, 4, 5, 9),
            ],
        ),
    ],
    ids=["decimal_8_2", "decimal_negative_scale", "fixed_binary_4", "timestamp_ns"],
)
def test_the_zero_write_keeps_the_type_and_the_neighbours_exact(
    kind: pa.DataType, values: list[Any]
) -> None:
    source, out = _scrubbed(kind, values)
    assert out.schema.field("c").type == kind
    assert out.column("c").to_pylist() == [values[0], None, values[2]]
    needle = _cell_bytes(source.column("c").chunk(0).slice(1, 1))
    assert needle not in pickle.dumps(out) + _ipc(out)


def test_a_null_typed_column_is_returned_unchanged() -> None:
    column = pa.chunked_array([pa.nulls(3)])
    failed = pa.array([False, True, False])
    assert blank_cells(column, failed) is column
    table = pa.table({"c": pa.nulls(3)})
    assert clear_failed_cells(table, {"c": [1]}).equals(table)


def test_a_failed_position_that_is_already_null_is_skipped_even_in_an_unsupported_type() -> None:
    table = pa.table({"c": pa.array([[1, 2], None, [3]], pa.list_(pa.int64()))})
    assert clear_failed_cells(table, {"c": [1]}).equals(table)


def test_an_unsupported_type_is_reported_as_none() -> None:
    column = pa.chunked_array([pa.array([[1]], pa.list_(pa.int64()))])
    assert blank_cells(column, pa.array([True])) is None


def test_an_allocation_failure_while_building_the_zero_stays_a_memory_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decoy_engine.execution import _row_errors

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise pa.ArrowMemoryError("out of memory")

    monkeypatch.setattr(_row_errors.pa, "scalar", refuse)
    table = pa.table({"c": pa.array([1, 2], pa.int64())})
    with pytest.raises(MemoryError):
        clear_failed_cells(table, {"c": [0]})


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        (pa.decimal256(76, -1), [Decimal("1E+1"), Decimal("2E+1")]),
        (pa.decimal128(38, -2), [Decimal("1E+2"), Decimal("2E+2")]),
        (pa.decimal256(76, 0), [Decimal(10**75), Decimal(2)]),
    ],
    ids=["d256_neg_scale", "d128_neg_scale", "d256_full_precision"],
)
def test_a_decimal_at_its_precision_limit_is_scrubbed_at_its_own_type(
    kind: pa.DataType, values: list[Decimal]
) -> None:
    column = pa.chunked_array([pa.array([*values, None], type=kind)])
    blanked = blank_cells(column, pa.array([False, True, False]))
    assert blanked is not None and blanked.type == kind
    assert blanked.to_pylist() == [values[0], None, None]
    zeroed = pa.chunked_array([pa.array(values, type=kind)])
    raw = blank_cells(zeroed, pa.array([False, True])).chunk(0).buffers()[1].to_pybytes()
    second = raw[kind.byte_width : 2 * kind.byte_width]
    assert second == b"\0" * kind.byte_width


def test_a_sliced_multi_chunk_decimal_keeps_its_neighbours() -> None:
    kind = pa.decimal256(76, -1)
    first = pa.array([Decimal("1E+1"), Decimal("2E+1"), Decimal("3E+1")], type=kind).slice(1)
    second = pa.array([Decimal("4E+1"), None], type=kind)
    blanked = blank_cells(pa.chunked_array([first, second]), pa.array([True, False, False, True]))
    assert blanked is not None
    assert blanked.to_pylist() == [None, Decimal("3E+1"), Decimal("4E+1"), None]
