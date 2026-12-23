"""`resolve_source_schema`: a source column's type comes from its physical type or a declaration,
never from a cell. An unmatched header may itself be a data value, so no text or repr carries it."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.declared_casting import DeclaredCastContractError
from decoy_engine.contracts.source_schema import resolve_source_schema

_TYPED = [
    pa.int64(),
    pa.uint64(),
    pa.float64(),
    pa.bool_(),
    pa.string(),
    pa.large_string(),
    pa.date32(),
    pa.timestamp("ns", tz="UTC"),
    pa.decimal128(10, 2),
    pa.duration("s"),
    pa.dictionary(pa.int32(), pa.string()),
    pa.dictionary(pa.int8(), pa.float64()),
    pa.list_(pa.int64()),
]


@pytest.mark.parametrize("dtype", _TYPED, ids=str)
@pytest.mark.parametrize(
    "columns",
    [[{"name": "c"}], [{"name": "c", "dtype": "int8"}], []],
    ids=["entry", "entry-naming-another-type", "no-entry"],
)
def test_typed_fields_keep_their_physical_type(
    dtype: pa.DataType, columns: list[dict[str, Any]]
) -> None:
    physical = pa.schema([("c", dtype)])

    result = resolve_source_schema(columns, physical)

    assert result.schema == physical
    assert result.unresolved == ()


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("string", pa.string()),
        ("int64", pa.int64()),
        ("date32", pa.date32()),
        ("decimal128(10, 2)", pa.decimal128(10, 2)),
        ("timestamp[us, tz=UTC]", pa.timestamp("us", tz="UTC")),
    ],
)
def test_null_field_takes_its_declared_dtype(declared: str, expected: pa.DataType) -> None:
    other = pa.field("b", pa.int32(), nullable=False, metadata={b"k": b"v"})
    physical = pa.schema(
        [pa.field("a", pa.null(), metadata={b"f": b"1"}), other], metadata={b"owner": b"x"}
    )

    result = resolve_source_schema([{"name": "a", "dtype": declared}], physical)

    assert result.unresolved == ()
    want = pa.schema(
        [pa.field("a", expected, metadata={b"f": b"1"}), other], metadata={b"owner": b"x"}
    )
    assert result.schema is not None
    assert result.schema.equals(want, check_metadata=True)
    assert result.schema.field("a").metadata == {b"f": b"1"}


_TEXT_CONTRACT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
_PACKED_CONTRACT = {
    "logical_type": "decimal",
    "parse_format": {"id": "cobol/comp-3/v1", "precision": 5, "scale": 2},
}


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (_TEXT_CONTRACT, pa.string()),
        (_PACKED_CONTRACT, pa.binary()),
        ({**_PACKED_CONTRACT, "dtype": "int32"}, pa.int32()),
        ({**_PACKED_CONTRACT, "dtype": "float64"}, pa.binary()),
    ],
    ids=["text", "packed", "dtype-wins", "inexact-dtype-falls-back"],
)
def test_null_field_under_a_cast_contract_is_text_or_binary(
    entry: dict[str, Any], expected: pa.DataType
) -> None:
    result = resolve_source_schema([{"name": "a", **entry}], pa.schema([("a", pa.null())]))

    assert result.schema == pa.schema([("a", expected)])


def test_invalid_contract_fields_raise_the_registered_rejection() -> None:
    entry = {"name": "a", "logical_type": "string"}

    with pytest.raises(DeclaredCastContractError) as caught:
        resolve_source_schema([entry], pa.schema([("a", pa.null())]))

    assert caught.value.__cause__ is None
