"""`resolve_source_schema`: a source column's type comes from its physical type or a declaration,
never from a cell. An unmatched header may itself be a data value, so no text or repr carries it."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.declared_casting import DeclaredCastContractError
from decoy_engine.contracts.source_schema import (
    UnresolvedColumn,
    resolve_source_schema,
    typed_source_table,
    unresolved_text,
)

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
        # Under a contract `dtype` names the type after parsing, not the raw input.
        ({**_PACKED_CONTRACT, "dtype": "decimal128(5, 2)"}, pa.binary()),
        ({**_TEXT_CONTRACT, "dtype": "int64"}, pa.string()),
        ({**_PACKED_CONTRACT, "dtype": "float64"}, pa.binary()),
    ],
    ids=["text", "packed", "packed-with-dtype", "text-with-dtype", "inexact-dtype"],
)
def test_null_field_under_a_cast_contract_is_text_or_binary(
    entry: dict[str, Any], expected: pa.DataType
) -> None:
    result = resolve_source_schema([{"name": "a", **entry}], pa.schema([("a", pa.null())]))

    assert result.schema == pa.schema([("a", expected)])


@pytest.mark.parametrize("extra", [{}, {"dtype": "string"}], ids=["no-dtype", "dtype"])
def test_invalid_contract_fields_raise_the_registered_rejection(extra: dict[str, str]) -> None:
    entry = {"name": "a", "logical_type": "string", **extra}

    with pytest.raises(DeclaredCastContractError) as caught:
        resolve_source_schema([entry], pa.schema([("a", pa.null())]))

    assert caught.value.__cause__ is None


def test_null_field_without_a_declaration_is_unresolved() -> None:
    physical = pa.schema([("a", pa.int64()), ("b", pa.null()), ("c", pa.null())])

    result = resolve_source_schema([{"name": "b"}, {"name": "c"}], physical)

    assert result.schema is None
    assert result.unresolved == (
        UnresolvedColumn(position=2, count=3, kind="undeclared", column="b"),
        UnresolvedColumn(position=3, count=3, kind="undeclared", column="c"),
    )
    assert unresolved_text("t", result.unresolved[0]) == (
        "source t column b has no type in the data and none in the config; "
        "add dtype to the column, or give the column a typed dtype before the call"
    )


@pytest.mark.parametrize(
    "declared", ["float64", "decimal", 4711], ids=["float", "bare-decimal", "non-string"]
)
def test_inexact_dtype_is_unresolved_without_echoing_it(declared: Any) -> None:
    result = resolve_source_schema(
        [{"name": "a", "dtype": declared}], pa.schema([("a", pa.null())])
    )

    assert result.schema is None
    (item,) = result.unresolved
    assert (item.kind, item.column) == ("inexact_dtype", "a")
    text = unresolved_text("t", item)
    assert text == (
        "source t column a declares a dtype that names no exact Arrow type; use string, "
        "large_string, bool, an integer width, date32, timestamp[unit] or decimal128(p, s)"
    )
    # The listed `decimal128(p, s)` contains "decimal"; the exact-text check above covers that one.
    if declared != "decimal":
        assert str(declared) not in text


@pytest.mark.parametrize(
    "spelling",
    [
        "string",
        "large_string",
        "bool",
        *(f"{sign}int{width}" for sign in ("", "u") for width in (8, 16, 32, 64)),
        "date32",
        *(f"timestamp[{unit}]" for unit in ("s", "ms", "us", "ns")),
        "decimal128(10, 2)",
    ],
)
def test_every_type_the_inexact_text_lists_resolves(spelling: str) -> None:
    result = resolve_source_schema(
        [{"name": "a", "dtype": spelling}], pa.schema([("a", pa.null())])
    )

    assert result.unresolved == ()


def test_a_matched_unsafe_name_is_withheld_in_text() -> None:
    name = "https://user:hunter2@example.test/export"

    result = resolve_source_schema([{"name": name}], pa.schema([(name, pa.null())]))

    (item,) = result.unresolved
    assert item.column == name
    # The record holds the config's own identifier as written; `unresolved_text` renders it.
    assert f"column={name!r}" in repr(result)
    text = unresolved_text("t", item)
    assert text.startswith("source t column <name> has no type")
    assert "hunter2" not in text and name not in text


def test_an_unsafe_table_name_is_withheld_in_text() -> None:
    result = resolve_source_schema([], pa.schema([("a", pa.null())]))

    text = unresolved_text("https://u:p@h/x", result.unresolved[0])

    assert text.startswith("source <name> column 1 of 1 ")
    assert "u:p@h" not in text


def test_null_field_with_no_entry_is_shown_by_position() -> None:
    header = "123-45-6789"
    physical = pa.schema([("a", pa.int64()), (header, pa.null()), ("c", pa.string())])

    result = resolve_source_schema([{"name": "a"}, {"name": "c"}], physical)

    (item,) = result.unresolved
    assert item.column is None
    text = unresolved_text("t", item)
    assert text == (
        "source t column 2 of 3 has no type in the data and no columns entry; add a columns "
        "entry with dtype, or give the column a typed dtype before the call"
    )
    assert header not in text
    assert header not in repr(result)


@pytest.mark.parametrize(
    "dtype",
    [
        pa.list_(pa.null()),
        pa.struct([("x", pa.int64()), ("y", pa.null())]),
        pa.dictionary(pa.int8(), pa.null()),
        pa.map_(pa.string(), pa.null()),
        pa.list_(pa.struct([("y", pa.list_(pa.null()))])),
    ],
    ids=["list", "struct-child", "dictionary-values", "map-value", "deep"],
)
@pytest.mark.parametrize("has_entry", [True, False], ids=["entry", "no-entry"])
def test_untyped_nested_field_is_unresolved(dtype: pa.DataType, has_entry: bool) -> None:
    header = "123-45-6789"
    columns = [{"name": header, "dtype": "string"}] if has_entry else []

    result = resolve_source_schema(columns, pa.schema([(header, dtype)]))

    assert result.schema is None
    (item,) = result.unresolved
    assert item.kind == "nested"
    text = unresolved_text("t", item)
    if has_entry:
        assert item.column == header
        assert text == (
            f"source t column {header} has an untyped nested field; cast it to a typed list, "
            "struct or dictionary before the call"
        )
    else:
        assert item.column is None
        assert text == (
            "source t column 1 of 1 has an untyped nested field and no columns entry; cast it "
            "to a typed list, struct or dictionary before the call"
        )
        assert header not in text and header not in repr(result)


def test_the_pandas_key_is_always_dropped() -> None:
    physical = pa.schema([("a", pa.int64())], metadata={b"pandas": b"{}", b"owner": b"x"})

    result = resolve_source_schema([], physical)

    assert result.schema is not None
    assert result.schema.metadata == {b"owner": b"x"}
    alone = resolve_source_schema([], pa.schema([("a", pa.int64())], metadata={b"pandas": b"{}"}))
    assert alone.schema is not None
    assert alone.schema.metadata is None


def _buffer_addresses(column: pa.ChunkedArray) -> list[int | None]:
    return [
        None if buffer is None else buffer.address
        for chunk in column.chunks
        for buffer in chunk.buffers()
    ]


def test_all_null_column_becomes_typed_nulls() -> None:
    data = pa.table({"a": pa.nulls(3), "b": pa.array([1, None, 3], pa.int64()), "c": ["x"] * 3})
    resolved = resolve_source_schema(
        [{"name": "a", "dtype": "decimal128(10, 2)"}], data.schema
    ).schema
    assert resolved is not None

    typed = typed_source_table(data, resolved)

    assert typed.schema.equals(resolved, check_metadata=True)
    assert typed.column("a").type == pa.decimal128(10, 2)
    assert (typed.num_rows, typed.column("a").null_count) == (3, 3)
    for name in ("b", "c"):
        assert _buffer_addresses(typed.column(name)) == _buffer_addresses(data.column(name))


def test_an_equal_table_is_returned_unchanged() -> None:
    data = pa.table({"a": [1, 2]}).replace_schema_metadata({b"owner": b"x"})

    assert typed_source_table(data, data.schema) is data
    assert typed_source_table(data, data.schema.remove_metadata()) is not data


@pytest.mark.parametrize(
    "resolved",
    [
        pa.schema([("a", pa.int64()), ("z", pa.string())]),
        pa.schema([("a", pa.int32()), ("b", pa.string())]),
        pa.schema([("a", pa.int64())]),
        pa.schema([("b", pa.string()), ("a", pa.int64())]),
    ],
    ids=["another-name", "another-type", "fewer-fields", "another-order"],
)
def test_a_schema_for_another_table_is_a_value_error(resolved: pa.Schema) -> None:
    data = pa.table({"a": [1], "b": pa.nulls(1)})

    with pytest.raises(ValueError, match="does not describe this table"):
        typed_source_table(data, resolved)


def test_a_table_with_no_columns_keeps_its_rows() -> None:
    data = pa.table({"a": [1, 2]}).replace_schema_metadata({b"pandas": b"{}"}).select([])
    assert (data.num_rows, data.schema.metadata) == (2, {b"pandas": b"{}"})
    resolved = resolve_source_schema([], data.schema).schema
    assert resolved is not None

    typed = typed_source_table(data, resolved)

    assert (typed.num_rows, typed.num_columns) == (2, 0)
    assert typed.schema.metadata is None
