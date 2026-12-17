"""The pandas byte price is an allowlist of one proven allocation, so it is a one-way floor.

The guard refuses a run only when a strict lower bound passes the kill ceiling. A price above the
real allocation could refuse a run that fits. pandas can hand back a zero-copy view of an Arrow
buffer for strings, dictionary codes, extension dtypes, legacy descriptors and a stored index, so
the floor counts only the allocation the converter is proven to make: the exact-int reread (the
values plus a one-byte mask, a new array every time). Everything else is charged 0.

Over a corpus of Arrow types, with and without nulls, under several pandas metadata spellings,
selected as exact integers or not, in one chunk or three: an exact-int cell is priced equal to
what the converter allocates, and every other cell is priced 0. The unsupported fixtures are
listed before any conversion, so a conversion failure on a supported fixture fails the test.

Mutations: an exact integer charged 9 bytes for int8, the exact-int term dropped, and any other
column charged 8 bytes each turn a named cell red below.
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
from decoy_engine.execution.pipeline._resident_bytes import pandas_bytes
from decoy_engine.internal.pandas_compat import table_to_pandas_exact_ints

_ROWS = 63
_MOMENT = datetime.datetime(2020, 1, 1)


class _Int8Extension(pa.ExtensionType):
    """A user extension type over int8: the schema says nothing about its pandas form."""

    def __init__(self) -> None:
        super().__init__(pa.int8(), "decoy.test.int8_extension")

    def __arrow_ext_serialize__(self) -> bytes:
        return b""

    @classmethod
    def __arrow_ext_deserialize__(cls, storage_type: pa.DataType, serialized: bytes) -> Any:
        return cls()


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
    """Bytes the converted frame holds that are not a buffer of the input table.

    Python objects a column points at (`str`, `Decimal`, dates) are left out: the price charges
    the pointer only, which is the floor.
    """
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


_SHARED_TYPES = [
    pa.int8(),
    pa.int64(),
    pa.uint16(),
    pa.float32(),
    pa.float64(),
    pa.bool_(),
    pa.binary(),
    pa.large_binary(),
    pa.string(),
    pa.large_string(),
    pa.timestamp("us"),
]


@pytest.mark.parametrize("arrow_type", _SHARED_TYPES, ids=str)
def test_a_pyarrow_spelled_column_shares_its_payload_and_is_charged_zero(
    arrow_type: pa.DataType,
) -> None:
    table = _with_dtype(pa.table({"c": _sample(arrow_type)}), pd.ArrowDtype(arrow_type).name)
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    payload = frame["c"].array._pa_array.chunks[0].buffers()[-1]
    assert _inside(payload.address, _ranges(table))  # the same bytes, not a copy
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


def _sample(arrow_type: pa.DataType) -> pa.Array:
    if pa.types.is_integer(arrow_type):
        return pa.array(range(_ROWS), arrow_type)
    if pa.types.is_floating(arrow_type):
        return pa.array([float(i) for i in range(_ROWS)], arrow_type)
    if pa.types.is_boolean(arrow_type):
        return pa.array([i % 2 == 0 for i in range(_ROWS)], arrow_type)
    if pa.types.is_timestamp(arrow_type):
        return pa.array([_MOMENT + datetime.timedelta(hours=i) for i in range(_ROWS)], arrow_type)
    if pa.types.is_binary(arrow_type) or pa.types.is_large_binary(arrow_type):
        return pa.array([f"v{i}".encode() for i in range(_ROWS)], arrow_type)
    return pa.array([f"v{i}" for i in range(_ROWS)], arrow_type)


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
    "extension": _Int8Extension(),
}
_INTEGER_KINDS = ("int8", "int64", "uint64")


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
        "dictionary": ["a", "b", "c"] * (_ROWS // 3),
        "timestamp": [_MOMENT + datetime.timedelta(hours=i) for i in range(_ROWS)],
        "timestamp_tz": [
            (_MOMENT + datetime.timedelta(hours=i)).replace(tzinfo=datetime.timezone.utc)
            for i in range(_ROWS)
        ],
        "date32": [_MOMENT.date() + datetime.timedelta(days=i) for i in range(_ROWS)],
        "decimal": [decimal.Decimal("1.25")] * _ROWS,
        "list": [[i] for i in range(_ROWS)],
        "extension": list(range(_ROWS)),
    }[kind]


def _array(kind: str, values: list[Any]) -> pa.Array:
    if kind == "extension":
        return pa.ExtensionArray.from_storage(_CORPUS[kind], pa.array(values, pa.int8()))
    return pa.array(values, _CORPUS[kind])


def _column(kind: str, values: list[Any], chunks: int) -> pa.ChunkedArray:
    size = -(-len(values) // chunks)
    parts = [_array(kind, values[i : i + size]) for i in range(0, len(values), size)]
    return pa.chunked_array(parts, parts[0].type)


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
        "timestamp": "timestamp[us][pyarrow]",
        "timestamp_tz": "timestamp[us, tz=UTC][pyarrow]",
        "date32": "date32[day][pyarrow]",
        "binary": "binary[pyarrow]",
    }.get(kind)


def _unsupported(kind: str, numpy_type: str | None, selected: bool) -> bool:
    """Fixtures that do not describe a column pandas writes: listed before any conversion."""
    if selected and kind not in _INTEGER_KINDS:
        return True  # only an integer column is selected as an exact integer
    if numpy_type == "string" and kind not in ("string", "large_string"):
        return True  # pandas writes the string spelling only for string columns
    return numpy_type == "own" and _own_spelling(kind) is None  # no Arrow-backed spelling


_CELLS = [
    (kind, nulls, numpy_type, selected, chunks)
    for kind in sorted(_CORPUS)
    for nulls in (False, True)
    for numpy_type in _SPELLINGS
    for selected in (False, True)
    for chunks in (1, 3)
    if not _unsupported(kind, numpy_type, selected)
]


def test_the_supported_corpus_is_the_whole_matrix_less_the_listed_unsupported_cells() -> None:
    every = len(_CORPUS) * 2 * len(_SPELLINGS) * 2 * 2
    assert len(_CELLS) == 220  # a count that moves only when a fixture is listed as unsupported
    assert 0 < every - len(_CELLS) < every
    assert not any(_unsupported(k, n, s) for k, _, n, s, _ in _CELLS)


@pytest.mark.parametrize(
    ("kind", "nulls", "numpy_type", "selected", "chunks"),
    _CELLS,
    ids=lambda v: str(v),
)
def test_a_cell_is_priced_the_exact_int_reread_or_zero(
    kind: str, nulls: bool, numpy_type: str | None, selected: bool, chunks: int
) -> None:
    if numpy_type == "own":
        numpy_type = _own_spelling(kind)
    values = [None if nulls and i % 7 == 0 else v for i, v in enumerate(_values(kind))]
    table = _with_dtype(pa.table({"c": _column(kind, values, chunks)}), numpy_type)
    names = {"c"} if selected else set()
    frame = table_to_pandas_exact_ints(table, names, on_unrepresentable=_refuse)  # must not raise
    priced = pandas_bytes([resident_spec(table, exact_ints=names)])
    allocated = _new_bytes(frame, _ranges(table))
    if selected:
        width = table.schema.field("c").type.bit_width // 8
        assert priced == _ROWS * (width + 1) == allocated, (kind, nulls, numpy_type, chunks)
    else:
        assert priced == 0, (kind, nulls, numpy_type, chunks)  # unverified: no charge
        assert priced <= allocated
    # A lazy table sees only the schema and prices the same.
    assert pandas_bytes([lazy_spec(table.num_rows, table.schema, exact_ints=names)]) == priced


def test_an_unnamed_extension_type_over_int8_is_priced_zero() -> None:
    """The schema cannot bound an extension type, so it adds nothing to the floor."""
    table = pa.table({"c": _column("extension", _values("extension"), 1)})
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert _new_bytes(frame, _ranges(table)) > 0
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


@pytest.mark.parametrize("index_type", [pa.int8(), pa.int32()], ids=str)
def test_a_dictionary_column_is_priced_zero_and_an_int8_index_is_the_input_buffer(
    index_type: pa.DataType,
) -> None:
    """A null-free single chunk with signed int8 indices hands pandas the codes as a view."""
    indices = pa.array([0, 1] * (_ROWS // 2) + [0], index_type)
    table = pa.table({"c": pa.DictionaryArray.from_arrays(indices, pa.array(["a", "b"]))})
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    if index_type == pa.int8():
        codes = frame["c"].cat.codes.to_numpy(copy=False)
        assert codes.ctypes.data == indices.buffers()[1].address  # no new allocation
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


@pytest.mark.parametrize("storage", ["python", "pyarrow"])
def test_a_string_column_is_priced_zero_under_either_pandas_string_storage(storage: str) -> None:
    with pd.option_context("mode.string_storage", storage):
        frame = pd.DataFrame({"s": pd.array(["x"] * _ROWS, dtype="string")})
        table = pa.Table.from_pandas(frame, preserve_index=False)
        assert table.schema.pandas_metadata["columns"][0]["numpy_type"] == "string"
        table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
        assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


def test_a_legacy_descriptor_without_a_field_name_is_priced_zero() -> None:
    """An older descriptor names the column by `name` alone. Nothing is read from it."""
    table = pa.table({"c": pa.array(range(_ROWS), pa.int64())})
    meta = {"columns": [{"name": "c", "numpy_type": "int64[pyarrow]"}], "index_columns": []}
    table = table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})
    table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


def test_a_stored_index_is_priced_zero_and_its_buffer_stays_in_the_input() -> None:
    index = pd.Index(np.arange(_ROWS, dtype=np.int64), name="ix")
    frame = pd.DataFrame({"v": np.zeros(_ROWS, dtype=np.int8)}, index=index)
    table = pa.Table.from_pandas(frame, preserve_index=True)
    restored = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert (
        restored.index.to_numpy(copy=False).ctypes.data == table["ix"].chunk(0).buffers()[1].address
    )
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0
    assert (
        resident_spec(table, exact_ints=set()).resident_input_bytes == table.get_total_buffer_size()
    )


@pytest.mark.parametrize("chunks", [1, 3], ids=["one_chunk", "three_chunks"])
def test_a_timestamp_pyarrow_column_is_priced_zero_because_the_frame_keeps_the_arrow_buffers(
    chunks: int,
) -> None:
    arrow_type = pa.timestamp("us")
    values = _values("timestamp")
    size = -(-len(values) // chunks)
    column = pa.chunked_array(
        [pa.array(values[i : i + size], arrow_type) for i in range(0, len(values), size)]
    )
    table = _with_dtype(pa.table({"c": column}), "timestamp[us][pyarrow]")
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert _new_bytes(frame, _ranges(table)) == 0
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0
    assert pandas_bytes([lazy_spec(table.num_rows, table.schema, exact_ints=set())]) == 0


def test_a_timestamp_without_the_pyarrow_spelling_is_a_numpy_copy_priced_zero() -> None:
    table = pa.table({"c": pa.array(_values("timestamp"), pa.timestamp("us"))})
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert _new_bytes(frame, _ranges(table)) >= _ROWS * 8  # a real copy, but not a proven one
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


@pytest.mark.parametrize("arrow_type", [pa.int8(), pa.int64()], ids=str)
@pytest.mark.parametrize("spelled", [False, True], ids=["numpy", "arrow_backed"])
def test_a_selected_integer_is_charged_its_width_plus_a_mask_byte_even_when_arrow_backed(
    arrow_type: pa.DataType, spelled: bool
) -> None:
    table = pa.table({"c": pa.array(list(range(_ROWS)), arrow_type)})
    if spelled:
        table = _with_dtype(table, pd.ArrowDtype(arrow_type).name)
    frame = table_to_pandas_exact_ints(table, {"c"}, on_unrepresentable=_refuse)
    priced = pandas_bytes([resident_spec(table, exact_ints={"c"})])
    assert priced == _ROWS * (arrow_type.bit_width // 8 + 1) == _new_bytes(frame, _ranges(table))
    if spelled:
        # Unselected, the Arrow-backed integer is the input's own buffer: nothing is charged.
        assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


def test_a_boolean_with_a_null_is_priced_zero_though_it_becomes_an_object_column() -> None:
    table = pa.table({"c": pa.array([None, True, False, True], pa.bool_())})
    frame = table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert frame["c"].dtype == np.dtype(object)
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0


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
def test_object_backed_cells_are_priced_zero(kind: str, chunks: int) -> None:
    """Date, time, bytes and decimal cells point at Python objects whose count the schema cannot
    give (equal values share one object), so the pointer array is not a proven allocation."""
    table = _repeated_table(kind, 60, chunks=chunks)
    table_to_pandas_exact_ints(table, set(), on_unrepresentable=_refuse)
    assert pandas_bytes([resident_spec(table, exact_ints=set())]) == 0, kind
    assert pandas_bytes([lazy_spec(60, table.schema, exact_ints=set())]) == 0, kind
