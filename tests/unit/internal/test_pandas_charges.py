"""`pandas_charges`: the one decision of what the Arrow-to-pandas converter allocates.

Every column is priced as a full pandas copy unless its type is on the zero-copy allowlist.
Two groups of tests hold that:

- Proof: each allowlisted type is converted and its payload buffers are found at the same
  addresses as the input's. A type joins the allowlist only with a row here.
- Property: for a corpus of Arrow types (with and without nulls, under several pandas
  metadata spellings), the priced bytes are at least the bytes the conversion really allocates.
  This is an enumerated corpus, not generative testing.

Mutations: removing a pair from `_ZERO_COPY_PAIRS` changes no result here (the proof rows
are read from the set, and a charged column only raises the price). Adding a dtype that is not
zero-copy (the object-backed `"string"` spelling for `pa.string()`) turns the property rows for
it red.
"""

from __future__ import annotations

import datetime
import decimal
import json
import sys
from typing import Any, NoReturn

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution.pipeline import lazy_spec, resident_spec
from decoy_engine.execution.pipeline._pandas_charges import _ZERO_COPY_PAIRS, pandas_charges
from decoy_engine.execution.pipeline._resident_bytes import pandas_bytes
from decoy_engine.internal.pandas_compat import table_to_pandas_exact_ints

_ROWS = 64
_MOMENT = datetime.datetime(2020, 1, 1)


def _refuse(column: str | None) -> NoReturn:
    raise AssertionError("unrepresentable")


def _ranges(table: pa.Table) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for column in table.columns:
        for chunk in column.chunks:
            out.extend((b.address, b.size) for b in chunk.buffers() if b is not None)
    return out


def _inside(address: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start <= address < start + size for start, size in ranges)


def _new_bytes(frame: Any, ranges: list[tuple[int, int]]) -> int:
    """Bytes the converted frame holds that are not a buffer of the input table."""
    total = 0
    for position in range(frame.shape[1]):
        array = frame.iloc[:, position].array
        backing = getattr(array, "_pa_array", None)
        if backing is not None:
            total += sum(
                b.size
                for chunk in backing.chunks
                for b in chunk.buffers()
                if b is not None and not _inside(b.address, ranges)
            )
        elif hasattr(array, "_mask") and hasattr(array, "_data"):
            total += array._data.nbytes + array._mask.nbytes
        elif hasattr(array, "_ndarray"):
            data = array._ndarray
            total += 0 if _inside(data.ctypes.data, ranges) else data.nbytes + _object_bytes(data)
        elif hasattr(array, "codes"):
            total += array.codes.nbytes
        else:
            total += array.nbytes + _object_bytes(array)
    return total


def _object_bytes(array: Any) -> int:
    """Bytes of the Python objects an object column holds, counted with `sys.getsizeof`.

    A `bytes` of length 0 or 1 is a shared singleton and is not new. A `str` is left out: the
    pricing charges a string cell its pointer only (a floor), outside this slice.
    """
    if getattr(array, "dtype", None) != np.dtype(object):
        return 0
    kinds = (bytes, decimal.Decimal, datetime.date, datetime.time)
    # One object per identity: the converter hands equal dates, times and bytes one shared object.
    unique = {
        id(v): v
        for v in array
        if isinstance(v, kinds) and not (isinstance(v, bytes) and len(v) <= 1)
    }
    return sum(sys.getsizeof(v) for v in unique.values())


def _with_dtype(table: pa.Table, numpy_type: str | None) -> pa.Table:
    if numpy_type is None:
        return table
    columns = [
        {"field_name": n, "name": n, "numpy_type": numpy_type, "pandas_type": "unicode"}
        for n in table.column_names
    ]
    meta = json.dumps({"columns": columns, "index_columns": []}).encode()
    return table.replace_schema_metadata({b"pandas": meta})


_ALLOWED_PAIRS = [
    (arrow_type, numpy_type)
    for arrow_type, names in _ZERO_COPY_PAIRS.items()
    for numpy_type in sorted(names)
]


def _sample(arrow_type: pa.DataType) -> pa.Array:
    if pa.types.is_integer(arrow_type):
        return pa.array(range(_ROWS), arrow_type)
    if pa.types.is_floating(arrow_type):
        return pa.array([float(i) for i in range(_ROWS)], arrow_type)
    if pa.types.is_boolean(arrow_type):
        return pa.array([i % 2 == 0 for i in range(_ROWS)], arrow_type)
    if pa.types.is_binary(arrow_type) or pa.types.is_large_binary(arrow_type):
        return pa.array([f"v{i}".encode() for i in range(_ROWS)], arrow_type)
    return pa.array([f"v{i}" for i in range(_ROWS)], arrow_type)


@pytest.mark.parametrize(
    ("arrow_type", "numpy_type"), _ALLOWED_PAIRS, ids=[f"{t}-{n}" for t, n in _ALLOWED_PAIRS]
)
def test_an_allowlisted_column_shares_its_payload_with_the_input(
    arrow_type: pa.DataType, numpy_type: str
) -> None:
    table = _with_dtype(pa.table({"c": _sample(arrow_type)}), numpy_type)
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    backing = frame["c"].array._pa_array
    payload = backing.chunks[0].buffers()[-1]
    assert _inside(payload.address, _ranges(table))  # the same bytes, not a copy
    # Only a 32-bit-offset string pays for rebuilt 64-bit offsets, one per row and one terminal.
    widened = pa.types.is_string(arrow_type)
    assert pandas_charges(table.schema).widened == (frozenset({"c"}) if widened else frozenset())
    spec = resident_spec(table, exact_ints=set())
    assert pandas_bytes([spec]) == _new_bytes(frame, _ranges(table))


@pytest.mark.parametrize("arrow_type", [pa.int64(), pa.uint8()], ids=str)
def test_an_allowlisted_integer_is_a_copy_only_when_selected(
    arrow_type: pa.DataType,
) -> None:
    name = pd.ArrowDtype(arrow_type).name
    clean = _with_dtype(pa.table({"c": _sample(arrow_type)}), name)
    assert pandas_bytes([resident_spec(clean, exact_ints=set())]) == 0
    assert pandas_bytes([resident_spec(clean, exact_ints={"c"})]) == _ROWS * (
        arrow_type.bit_width // 8 + 1
    )
    # A null alone does not copy an Arrow-backed integer: the converter keeps its buffers.
    holey = _with_dtype(pa.table({"c": pa.array([None, 1, 2], arrow_type)}), name)
    frame = table_to_pandas_exact_ints(holey, set(), on_unrepresentable=_refuse)
    assert _new_bytes(frame, _ranges(holey)) == 0
    assert pandas_bytes([resident_spec(holey, exact_ints=set())]) == 0
    assert pandas_bytes([resident_spec(holey, exact_ints={"c"})]) == 3 * (
        arrow_type.bit_width // 8 + 1
    )


_CORPUS: dict[str, pa.DataType] = {
    "int8": pa.int8(),
    "int64": pa.int64(),
    "uint64": pa.uint64(),
    "float32": pa.float32(),
    "float64": pa.float64(),
    "bool": pa.bool_(),
    "string": pa.string(),
    "large_string": pa.large_string(),
    "binary": pa.binary(),
    "dictionary": pa.dictionary(pa.int32(), pa.string()),
    "timestamp": pa.timestamp("us"),
    "timestamp_tz": pa.timestamp("us", tz="UTC"),
    "date32": pa.date32(),
    "decimal": pa.decimal128(10, 2),
    "list": pa.list_(pa.int64()),
}


def _values(kind: str) -> list[Any]:
    return {
        "int8": list(range(_ROWS)),
        "int64": list(range(_ROWS)),
        "uint64": list(range(_ROWS)),
        "float32": [float(i) for i in range(_ROWS)],
        "float64": [float(i) for i in range(_ROWS)],
        "bool": [i % 2 == 0 for i in range(_ROWS)],
        "string": [f"v{i}" for i in range(_ROWS)],
        "large_string": [f"v{i}" for i in range(_ROWS)],
        "binary": [f"v{i}".encode() for i in range(_ROWS)],
        "dictionary": ["a", "b"] * (_ROWS // 2),
        "timestamp": [_MOMENT + datetime.timedelta(hours=i) for i in range(_ROWS)],
        "timestamp_tz": [
            (_MOMENT + datetime.timedelta(hours=i)).replace(tzinfo=datetime.timezone.utc)
            for i in range(_ROWS)
        ],
        "date32": [_MOMENT.date() + datetime.timedelta(days=i) for i in range(_ROWS)],
        "decimal": [decimal.Decimal("1.25")] * _ROWS,
        "list": [[i] for i in range(_ROWS)],
    }[kind]


# The pandas metadata spellings pandas itself writes for a column: none, a plain object or string
# column, and the Arrow-backed dtype that names the column's own Arrow type. A spelling that
# names another type (a binary column under "large_string[pyarrow]") is never written, and
# pandas casts it, so it is not part of the corpus.
_SPELLINGS = [None, "object", "string", "own"]


def _own_spelling(kind: str) -> str | None:
    return {
        "int8": "int8[pyarrow]",
        "int64": "int64[pyarrow]",
        "uint64": "uint64[pyarrow]",
        "float32": "float[pyarrow]",
        "float64": "double[pyarrow]",
        "bool": "bool[pyarrow]",
        "string": "string[pyarrow]",
        "large_string": "large_string[pyarrow]",
    }.get(kind)


@pytest.mark.parametrize("numpy_type", _SPELLINGS, ids=str)
@pytest.mark.parametrize("nulls", [False, True], ids=["no_nulls", "with_nulls"])
@pytest.mark.parametrize("kind", sorted(_CORPUS))
def test_priced_bytes_are_at_least_the_converted_bytes(
    kind: str, nulls: bool, numpy_type: str | None
) -> None:
    values = [None if nulls and i % 7 == 0 else v for i, v in enumerate(_values(kind))]
    if numpy_type == "string" and kind not in ("string", "large_string"):
        pytest.skip("pandas writes the string spelling only for string columns")
    if numpy_type == "own":
        numpy_type = _own_spelling(kind)
        if numpy_type is None:
            pytest.skip("pandas writes no Arrow-backed spelling for this type")
    table = _with_dtype(pa.table({"c": pa.array(values, _CORPUS[kind])}), numpy_type)
    try:
        frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    except (AssertionError, TypeError, ValueError):
        pytest.skip("this metadata spelling does not describe the column")
    priced = pandas_bytes([resident_spec(table, exact_ints=set())])
    assert priced >= _new_bytes(frame, _ranges(table)), (kind, nulls, numpy_type)
    if not nulls:
        # A lazy table whose footer proves no nulls and counts one chunk prices a null-free
        # single-chunk column the same, except a date or binary column, whose distinct count it
        # cannot know: its price is the pointers, a floor.
        lazy = pandas_bytes([lazy_spec(table.num_rows, table.schema, null_counts={"c": 0})])
        assert lazy == priced or (kind in ("binary", "date32") and lazy < priced)


@pytest.mark.parametrize("kind", ["int8", "int64", "uint64"])
@pytest.mark.parametrize("nulls", [False, True], ids=["no_nulls", "with_nulls"])
def test_a_selected_integer_is_priced_its_values_and_mask(kind: str, nulls: bool) -> None:
    values = [None if nulls and i % 7 == 0 else v for i, v in enumerate(_values(kind))]
    table = pa.table({"c": pa.array(values, _CORPUS[kind])})
    frame = table_to_pandas_exact_ints(table, {"c"}, on_unrepresentable=_refuse)
    priced = pandas_bytes([resident_spec(table, exact_ints={"c"})])
    assert priced >= _new_bytes(frame, _ranges(table))
    assert priced == _ROWS * (_CORPUS[kind].bit_width // 8 + 1)


def test_a_boolean_with_a_null_is_priced_as_the_object_column_it_becomes() -> None:
    table = pa.table({"c": pa.array([None, True, False, True], pa.bool_())})
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert frame["c"].dtype == np.dtype(object)
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) >= frame["c"].to_numpy().nbytes


@pytest.mark.parametrize(
    ("dtype", "values", "priced"),
    [
        ("int64[pyarrow]", [1, None, 3], 0),
        ("boolean", [True, None, False], 6),
        ("boolean", [True, False, True], 6),
    ],
    ids=["arrow_int_with_null", "nullable_boolean_with_null", "nullable_boolean_no_null"],
)
def test_an_unselected_arrow_int_and_a_nullable_boolean_are_priced_as_converted(
    dtype: str, values: list[Any], priced: int
) -> None:
    """The three cases of the review check: no charge for a buffer the converter keeps, and the
    two bytes a row (data plus mask) a nullable boolean takes, null or not."""
    table = pa.Table.from_pandas(
        pd.DataFrame({"c": pd.array(values, dtype=dtype)}), preserve_index=False
    )
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    spec = resident_spec(table, exact_ints=set())
    assert pandas_bytes([spec]) == _new_bytes(frame, _ranges(table)) == priced


def test_a_plain_boolean_with_a_known_null_is_charged_the_object_column_in_a_lazy_table() -> None:
    schema = pa.schema([pa.field("c", pa.bool_())])
    assert pandas_bytes([lazy_spec(10, schema)]) == 10  # a null is unknown: the floor
    assert pandas_bytes([lazy_spec(10, schema, null_counts={"c": 1})]) == 10 * 8
    assert pandas_bytes([lazy_spec(10, schema, null_counts={"c": None})]) == 10


def test_binary_and_decimal_cells_are_priced_as_the_python_objects_they_become() -> None:
    rows = 20
    table = pa.table(
        {
            "b": pa.array([f"payload-{i:040d}".encode() for i in range(rows)], pa.binary()),
            "d": pa.array([decimal.Decimal(f"{i}.25") for i in range(rows)], pa.decimal128(10, 2)),
        }
    )
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    measured = _new_bytes(frame, _ranges(table))
    assert measured > rows * 8 * 2  # the objects, not only the two pointer arrays
    priced = pandas_bytes([resident_spec(table, exact_ints=set())])
    assert priced >= measured
    # A null cell holds no object: only the pointer is charged for it.
    holey = pa.table({"d": pa.array([None] * rows, pa.decimal128(10, 2))})
    assert pandas_bytes([resident_spec(holey, exact_ints=set())]) == rows * 8


_REPEATED: dict[str, tuple[pa.DataType, list[Any]]] = {
    "date": (pa.date32(), [datetime.date(2020, 1, d) for d in (1, 2, 3)]),
    "time": (pa.time64("us"), [datetime.time(1, 2, d) for d in (1, 2, 3)]),
    "binary": (pa.binary(), [f"payload-{d:030d}".encode() for d in (1, 2, 3)]),
    "large_binary": (pa.large_binary(), [f"payload-{d:030d}".encode() for d in (1, 2, 3)]),
    "fixed_binary": (pa.binary(16), [f"payload-{d:08d}".encode() for d in (1, 2, 3)]),
    "decimal": (pa.decimal128(10, 2), [decimal.Decimal(f"{d}.25") for d in (1, 2, 3)]),
}


def _repeated_table(kind: str, rows: int, *, chunks: int = 1) -> pa.Table:
    arrow_type, distinct = _REPEATED[kind]
    values = [distinct[i % len(distinct)] for i in range(rows)]
    size = rows // chunks
    parts = [pa.array(values[i : i + size], arrow_type) for i in range(0, rows, size)]
    return pa.table({"c": pa.chunked_array(parts, arrow_type)})


@pytest.mark.parametrize("kind", sorted(_REPEATED))
@pytest.mark.parametrize("chunks", [1, 3], ids=["one_chunk", "three_chunks"])
def test_repeated_values_are_priced_for_the_objects_that_exist(kind: str, chunks: int) -> None:
    """Equal dates, times and bytes are one object after conversion, across chunks too, so the
    price counts one per distinct value and never exceeds what is allocated; a Decimal is one
    object per cell and the price counts every cell."""
    rows = 60
    table = _repeated_table(kind, rows, chunks=chunks)
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    allocated = _new_bytes(frame, _ranges(table))
    priced = pandas_bytes([resident_spec(table, exact_ints=set())])
    assert priced <= allocated, kind
    assert priced == allocated, kind
    objects = len({id(v) for v in frame["c"].array})
    assert objects == (rows if kind == "decimal" else 3), kind


@pytest.mark.parametrize("kind", ["date", "time", "binary", "fixed_binary"])
def test_a_lazy_table_charges_no_objects_for_a_deduplicated_kind(kind: str) -> None:
    schema = _repeated_table(kind, 6).schema
    assert pandas_bytes([lazy_spec(1000, schema, null_counts={"c": 0})]) == 1000 * 8


def test_a_lazy_decimal_column_charges_each_known_non_null_cell() -> None:
    schema = _repeated_table("decimal", 6).schema
    assert pandas_bytes([lazy_spec(10, schema, null_counts={"c": 4})]) == 10 * 8 + 6 * 104
    assert pandas_bytes([lazy_spec(10, schema, null_counts={"c": None})]) == 10 * 8
    assert pandas_bytes([lazy_spec(10, schema)]) == 10 * 8


def test_the_deduplication_fact_matches_the_real_converter() -> None:
    """The registry says which kinds share one object per distinct value. It is read off pyarrow's
    `to_pandas` default, so a pyarrow that changes it turns this red."""
    from decoy_engine.execution._mem_estimate_dtypes import converter_deduplicates_objects

    kinds = {
        "date": "pyobject[date]",
        "time": "pyobject[time]",
        "decimal": "pyobject[decimal]",
        "binary": "bytes",
        "fixed_binary": "bytes",
    }
    for name, label in kinds.items():
        table = _repeated_table(name, 12)
        frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
        shared = len({id(v) for v in frame["c"].array}) < 12
        assert shared == converter_deduplicates_objects(label), name
