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
            total += 0 if _inside(data.ctypes.data, ranges) else data.nbytes
        elif hasattr(array, "codes"):
            total += array.codes.nbytes
        else:
            total += array.nbytes
    return total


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
def test_an_allowlisted_integer_that_is_selected_or_null_bearing_is_a_copy(
    arrow_type: pa.DataType,
) -> None:
    name = pd.ArrowDtype(arrow_type).name
    clean = _with_dtype(pa.table({"c": _sample(arrow_type)}), name)
    assert pandas_bytes([resident_spec(clean, exact_ints=set())]) == 0
    assert pandas_bytes([resident_spec(clean, exact_ints={"c"})]) == _ROWS * (
        arrow_type.bit_width // 8 + 1
    )
    holey = _with_dtype(pa.table({"c": pa.array([None, 1, 2], arrow_type)}), name)
    assert pandas_bytes([resident_spec(holey, exact_ints=set())]) == 3 * 8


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
        # A lazy table knows no nulls and counts one chunk: for a null-free single-chunk column
        # its price is the same.
        assert pandas_bytes([lazy_spec(table.num_rows, table.schema)]) == priced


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
