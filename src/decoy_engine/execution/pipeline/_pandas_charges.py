"""What the Arrow-to-pandas converter allocates, priced column by column.

`pandas_charges` is the one decision for both the resident and the lazy byte estimate, so the
two cannot disagree. It lives here, not in `internal/pandas_compat.py`, which holds the
converter it prices and is at its size limit.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

import pandas as pd
import pyarrow as pa

from decoy_engine._pandas_meta import pandas_nullable_columns
from decoy_engine.execution._mem_estimate_arrow import Fixed, classify_column
from decoy_engine.execution._mem_estimate_dtypes import fixed_width_dtype_bytes

pc: Any = importlib.import_module("pyarrow.compute")


# The (Arrow type, pandas dtype) pairs under which the converter hands the Arrow payload buffers to
# pandas without copying them; the dtype is the `numpy_type` of the table's pandas metadata. This
# is an allowlist: a column that is not named here is priced as a full pandas copy. Each pair is
# held by a test that converts the column and compares buffer addresses
# (tests/unit/internal/test_pandas_charges.py); add a pair only with that proof. An integer
# column the run selects as an exact integer is a copy even so; a null alone does not copy it.
def _arrow_dtype_names(*types: pa.DataType) -> dict[pa.DataType, frozenset[str]]:
    return {t: frozenset({pd.ArrowDtype(t).name}) for t in types}


_ZERO_COPY_PAIRS: Final[dict[pa.DataType, frozenset[str]]] = {
    **_arrow_dtype_names(
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.uint64(),
        pa.float32(),
        pa.float64(),
        pa.bool_(),
        pa.binary(),
        pa.large_binary(),
    ),
    # Either string dtype keeps the payload; the 32-bit-offset type gets 64-bit offsets rebuilt.
    pa.string(): frozenset({"string[pyarrow]", "large_string[pyarrow]"}),
    pa.large_string(): frozenset({"string[pyarrow]", "large_string[pyarrow]"}),
}
_OBJECT_POINTER_BYTES: Final = 8
_OFFSET_BYTES: Final = 8  # pandas keeps a string payload with 64-bit offsets
_BYTES_HEADER: Final = 33  # sys.getsizeof(b""); a bytes of length 0 or 1 is a shared singleton
_POINTER_LABEL_PREFIX: Final = "pyobject["


@dataclass(frozen=True)
class PandasCharges:
    """What converting one table to pandas adds, per column.

    `row_bytes` is the bytes per row the converted column allocates beyond the Arrow buffers
    (0 for a column that shares them). `widened` names the shared 32-bit-offset string columns:
    pandas rebuilds their offsets at 64 bits, so each chunk adds one terminal offset too.
    `object_cells` is the Python object each non-null cell of an object column holds (a Decimal,
    a date, a time), on top of its pointer in `row_bytes`; `bytes_columns` are the binary
    columns whose cells become `bytes` objects, sized by `resident_object_bytes`.
    """

    row_bytes: Mapping[str, int]
    widened: frozenset[str]
    object_cells: Mapping[str, int] = field(default_factory=dict)
    bytes_columns: frozenset[str] = frozenset()


def _pandas_dtype_names(schema: pa.Schema) -> dict[str, str]:
    meta = schema.pandas_metadata or {}
    return {
        entry["field_name"]: str(entry.get("numpy_type", ""))
        for entry in meta.get("columns", ())
        if entry.get("field_name") is not None
    }


def _nullable_label(t: pa.DataType) -> str:
    """The cost label of the pandas nullable extension dtype for an integer or boolean type."""
    if pa.types.is_boolean(t):
        return "boolean"
    return f"{'' if pa.types.is_signed_integer(t) else 'U'}Int{t.bit_width}"


def _copy_cost(t: pa.DataType, *, nullable: bool, has_nulls: bool) -> tuple[int, int, bool]:
    """`(row bytes, object bytes per non-null cell, cells are bytes)` of the pandas column built
    from a column of type `t`, read off the one width table (`fixed_width_dtype_bytes`).

    `nullable` is a pandas nullable extension array: the engine's exact-integer read, or a
    column the pandas metadata marks. A dictionary keeps codes no wider than its index type.
    A binary column is one pointer per row and one `bytes` per non-null cell. A type the width
    table does not price (strings, lists) is an object column charged its pointer only.
    """
    if pa.types.is_dictionary(t):
        return t.index_type.bit_width // 8, 0, False
    if pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_fixed_size_binary(t):
        return _OBJECT_POINTER_BYTES, 0, True
    if nullable and (pa.types.is_integer(t) or pa.types.is_boolean(t)):
        return fixed_width_dtype_bytes(_nullable_label(t)), 0, False
    priced = classify_column(t, has_nulls=has_nulls, masked=nullable)
    if not isinstance(priced, Fixed):
        return _OBJECT_POINTER_BYTES, 0, False
    width = fixed_width_dtype_bytes(priced.label)
    if priced.label.startswith(_POINTER_LABEL_PREFIX):
        return _OBJECT_POINTER_BYTES, width - _OBJECT_POINTER_BYTES, False
    return width, 0, False


def _zero_copy_dtypes(arrow_type: pa.DataType) -> frozenset[str]:
    try:
        return _ZERO_COPY_PAIRS.get(arrow_type, frozenset())
    except TypeError:  # an extension type that cannot be hashed is not on the allowlist
        return frozenset()


def pandas_charges(
    schema: pa.Schema,
    selected_ints: Iterable[str] = (),
    null_columns: Iterable[str] = (),
) -> PandasCharges:
    """The ONE decision of what the Arrow-to-pandas converter allocates, column by column.

    Every column is charged a full pandas copy unless it is on the zero-copy allowlist
    (`_ZERO_COPY_PAIRS`). `selected_ints` are the columns `table_to_pandas_exact_ints` re-reads
    as exact nullable integers: an integer in the set is a copy, and a null alone is not. A
    column on the allowlist shares its buffers whatever it holds. `null_columns` are the columns
    known to hold a null, which changes what an unshared integer or boolean becomes; a lazy table
    passes only the nulls its footer proves, so an unknown null is not charged. Resident and
    lazy pricing both call this, so the two cannot disagree.
    """
    selected = set(selected_ints)
    nulls = set(null_columns)
    dtypes = _pandas_dtype_names(schema)
    masked = pandas_nullable_columns(schema)
    row_bytes: dict[str, int] = {}
    object_cells: dict[str, int] = {}
    bytes_columns: set[str] = set()
    widened: set[str] = set()
    for field_ in schema:
        t, name = field_.type, field_.name
        reread = pa.types.is_integer(t) and name in selected
        if dtypes.get(name) in _zero_copy_dtypes(t) and not reread:
            widens = pa.types.is_string(t)
            row_bytes[name] = _OFFSET_BYTES if widens else 0
            if widens:
                widened.add(name)
            continue
        row, cell, is_bytes = _copy_cost(
            t, nullable=reread or name in masked, has_nulls=name in nulls
        )
        row_bytes[name] = row
        if cell:
            object_cells[name] = cell
        if is_bytes:
            bytes_columns.add(name)
    return PandasCharges(row_bytes, frozenset(widened), object_cells, frozenset(bytes_columns))


def known_object_bytes(
    rows: int, null_counts: Mapping[str, int | None], charges: PandasCharges
) -> int:
    """The Python objects the converted columns hold, from row and null counts alone.

    A column whose null count is unknown is charged none, and a `bytes` cell none either (its
    length is unknown), so the figure is a floor.
    """
    total = 0
    for name, cell in charges.object_cells.items():
        nulls = null_counts.get(name)
        if nulls is not None:
            total += (rows - nulls) * cell
    return total


def resident_object_bytes(table: pa.Table, charges: PandasCharges) -> int:
    """`known_object_bytes` from the table's own null counts, plus each `bytes` cell exactly."""
    counts = {n: table.column(n).null_count for n in charges.object_cells}
    total = known_object_bytes(table.num_rows, counts, charges)
    for name in charges.bytes_columns:
        total += _bytes_cell_bytes(table.column(name))
    return total


def _bytes_cell_bytes(column: pa.ChunkedArray) -> int:
    """Bytes of the `bytes` objects a binary column becomes: header plus payload per cell longer
    than one byte (shorter ones are shared singletons)."""
    t = column.type
    if pa.types.is_fixed_size_binary(t):
        valid = len(column) - column.null_count
        return valid * (_BYTES_HEADER + t.byte_width) if t.byte_width > 1 else 0
    lengths = pc.binary_length(column)
    long = pc.filter(lengths, pc.greater(lengths, 1))
    return _BYTES_HEADER * len(long) + int(pc.sum(long).as_py() or 0)
