"""E-AT: the public exact read, `table_to_pandas_exact`, and its frozen delegate.

Every converter case runs through both public names. Expected values are literals written here.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, NoReturn

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import (
    ExecutionError,
    generated_table_to_pandas,
    reasons,
    table_to_pandas_exact,
    widened_columns,
)
from decoy_engine._pandas_meta import WIDENED_ATTR
from decoy_engine.internal import pandas_compat
from decoy_engine.safe_output import read_projection

BIG = 2**53 + 1
CODE = reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE
READERS = pytest.mark.parametrize("read", [table_to_pandas_exact, generated_table_to_pandas])
Reader = Callable[[pa.Table], Any]


def _ints(*values: int | None, kind: Any = None) -> pa.Array:
    return pa.array(list(values), kind or pa.int64())


def _stored(columns: dict[str, pa.Array], index: pd.Index | None = None) -> pa.Table:
    """A pandas-written table whose data columns are replaced by position with exact arrays."""
    n = len(next(iter(columns.values())))
    frame = pd.DataFrame({k: [0] * n for k in columns}, index=index)
    table = pa.Table.from_pandas(frame)
    for name, array in columns.items():
        position = table.schema.get_field_index(name)
        table = table.set_column(position, table.schema.field(name).with_type(array.type), array)
    return table


def _footer(table: pa.Table, change: Callable[[dict[str, Any]], None]) -> pa.Table:
    blob = json.loads(table.schema.metadata[b"pandas"])
    change(blob)
    return table.replace_schema_metadata(
        {**table.schema.metadata, b"pandas": json.dumps(blob).encode()}
    )


def _relabel(table: pa.Table, field: str, label: Any) -> pa.Table:
    def change(blob: dict[str, Any]) -> None:
        for entry in blob["columns"]:
            if entry["field_name"] == field:
                entry["name"] = label

    return _footer(table, change)


def _refused(read: Reader, table: pa.Table) -> ExecutionError:
    with pytest.raises(ExecutionError) as caught:
        read(table)
    exc = caught.value
    assert exc.code == CODE
    assert exc.__cause__ is None and exc.__context__ is None
    return exc


@READERS
def test_integers_keep_their_digits(read: Reader) -> None:
    table = pa.table(
        {"a": _ints(BIG, None), "b": _ints(1, 2), "c": _ints(2**64 - 1, None, kind=pa.uint64())}
    )
    frame = read(table)
    assert (
        str(frame["a"].dtype) == "Int64"
        and frame["a"].iloc[0] == BIG
        and pd.isna(frame["a"].iloc[1])
    )
    assert str(frame["b"].dtype) == "int64"
    assert str(frame["c"].dtype) == "UInt64" and frame["c"].iloc[0] == 2**64 - 1
    assert frame.index.equals(pd.RangeIndex(2)) and frame.index.name is None


@READERS
def test_stored_unnamed_index_is_not_a_column(read: Reader) -> None:
    table = _stored({"x": _ints(BIG, None)}, pd.Index([901, 902]))
    assert "__index_level_0__" in table.schema.names
    frame = read(table)
    assert list(frame.columns) == ["x"] and frame.index.equals(pd.RangeIndex(2))
    assert frame["x"].iloc[0] == BIG


@READERS
def test_named_index_between_fields_is_dropped_in_place(read: Reader) -> None:
    table = _stored(
        {"x": _ints(BIG, None), "z": _ints(5, None)}, pd.Index([901, 902], name="row_id")
    )
    table = table.select(["x", "row_id", "z"])
    frame = read(table)
    assert list(frame.columns) == ["x", "z"] and frame.index.equals(pd.RangeIndex(2))
    assert frame["x"].iloc[0] == BIG and frame["z"].iloc[0] == 5


@READERS
def test_multiindex_levels_are_dropped(read: Reader) -> None:
    index = pd.MultiIndex.from_arrays([[901, 902], ["p", "q"]], names=["a", "b"])
    frame = read(_stored({"x": _ints(BIG, None)}, index))
    assert list(frame.columns) == ["x"] and frame.index.equals(pd.RangeIndex(2))


@READERS
def test_metadata_range_index_gives_a_fresh_range(read: Reader) -> None:
    frame_in = pd.DataFrame({"x": [1, 2]}, index=pd.RangeIndex(5, 9, 2, name="r"))
    frame = read(pa.Table.from_pandas(frame_in, preserve_index=None))
    assert frame.index.equals(pd.RangeIndex(2)) and frame.index.name is None
    assert frame["x"].tolist() == [1, 2]


@READERS
def test_label_equal_to_an_index_field_name(read: Reader) -> None:
    table = _stored({"x": _ints(11, None)}, pd.Index([901, 902], name="row_id"))
    frame = read(_relabel(table, "x", "row_id"))
    assert list(frame.columns) == ["row_id"]
    assert str(frame["row_id"].dtype) == "Int64" and frame["row_id"].iloc[0] == 11


@READERS
def test_all_null_boolean_beside_a_stored_index(read: Reader) -> None:
    index = pd.Index([7, 8], name="row_id")
    frame_in = pd.DataFrame({"flag": pd.array([None, None], dtype="boolean")}, index=index)
    frame = read(pa.Table.from_pandas(frame_in))
    assert list(frame.columns) == ["flag"] and str(frame["flag"].dtype) == "boolean"
    assert frame["flag"].isna().tolist() == [True, True]


@READERS
def test_zero_field_tables_keep_their_row_count(read: Reader) -> None:
    index_only = pa.Table.from_pandas(pd.DataFrame(index=pd.Index([7, 8], name="row_id")))
    frame = read(index_only)
    assert frame.shape == (2, 0) and frame.index.equals(pd.RangeIndex(2))
    projected = pa.Table.from_pandas(pd.DataFrame({"a": [1, 2, 3]})).select([])
    assert b"pandas" in projected.schema.metadata
    frame = read(projected)
    assert frame.shape == (3, 0) and frame.index.equals(pd.RangeIndex(3))


@READERS
def test_nested_list_index_is_not_a_column(read: Reader) -> None:
    index = pd.Index([[701, None], [702, None]], tupleize_cols=False, name="row_id")
    frame = read(_stored({"id": _ints(1, 2)}, index))
    assert list(frame.columns) == ["id"]


@READERS
def test_display_labels(read: Reader) -> None:
    table = _stored({"x": _ints(BIG, None), "z": _ints(BIG, None)}, pd.Index([1, 2], name="r"))
    table = _relabel(_relabel(table, "x", "y"), "z", 5)
    frame = read(table)
    assert list(frame.columns) == ["y", "z"] and frame.columns.nlevels == 1
    assert frame["y"].iloc[0] == BIG and frame["z"].iloc[0] == BIG
    tupled = pa.Table.from_pandas(
        pd.DataFrame([[1]], columns=pd.MultiIndex.from_tuples([("a", "b")], names=["l1", "l2"]))
    )
    assert list(read(tupled).columns) == ["('a', 'b')"]


@READERS
def test_repeated_physical_fields_are_refused_before_conversion(
    read: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = pandas_compat.table_to_pandas_exact_ints
    monkeypatch.setattr(
        pandas_compat,
        "table_to_pandas_exact_ints",
        lambda *a, **k: calls.append(1) or real(*a, **k),
    )
    table = pa.Table.from_arrays([_ints(1), _ints(2), _ints(3)], names=["a", "a", "a"])
    _refused(read, table)
    assert calls == []


@READERS
def test_repeated_final_labels_are_refused(read: Reader) -> None:
    table = _relabel(_stored({"x": _ints(1, None), "token": _ints(BIG, None)}), "x", "token")
    exc = _refused(read, table)
    assert str(BIG) not in str(exc)


@READERS
def test_projected_out_index_keeps_the_data(read: Reader) -> None:
    table = _stored({"id": _ints(BIG, None)}, pd.Index([901, 902], name="row_id"))
    frame = read(table.drop_columns(["row_id"]))
    assert list(frame.columns) == ["id"] and frame["id"].iloc[0] == BIG
    flagged = _stored(
        {"id": _ints(BIG, None), "flag": pa.array([True, None])}, pd.Index([1, 2], name="row_id")
    )
    frame = read(flagged.drop_columns(["row_id"]))
    assert list(frame.columns) == ["id", "flag"] and frame["flag"].isna().tolist() == [False, True]


@READERS
def test_dictionary_with_unsigned_codes(read: Reader) -> None:
    dictionary = pa.DictionaryArray.from_arrays(
        pa.array([0, None], pa.uint64()), pa.array([BIG], pa.int64())
    )
    frame = read(pa.table({"d": dictionary}))
    assert str(frame["d"].dtype) == "category"
    assert frame["d"].cat.categories.tolist() == [BIG] and frame["d"].isna().tolist() == [
        False,
        True,
    ]


@READERS
def test_nested_integer_cells_stay_exact(read: Reader) -> None:
    frame = read(pa.table({"n": pa.array([[BIG, None]], pa.list_(pa.int64()))}))
    assert list(frame["n"].iloc[0]) == [BIG, None]


@READERS
def test_dtypes_equal_a_plain_read_of_the_same_footer(read: Reader) -> None:
    columns = {
        "i32": pd.array([1, None], dtype="Int32"),
        "pyi": pd.array([BIG, None], dtype="int64[pyarrow]"),
        "f64": pd.array([float("nan"), None], dtype="Float64"),
        "f32": pd.array([float("nan"), None], dtype="Float32"),
        "pyf": pd.array([float("nan"), None], dtype="double[pyarrow]"),
        "bool": pd.array([True, None], dtype="boolean"),
        "str": pd.array(["a", None], dtype="string"),
        "ts": pd.array(
            [pd.Timestamp(2**62 // 10**9 * 0 + 1), None], dtype="timestamp[ns][pyarrow]"
        ),
        "tz": pd.to_datetime(["2020-01-01", None]).tz_localize("UTC"),
        "cat": pd.Categorical(["a", None]),
        "plain": [1.5, float("nan")],
    }
    table = pa.Table.from_pandas(pd.DataFrame(columns, index=pd.Index([5, 6], name="row_id")))
    expected = table.to_pandas().reset_index(drop=True)
    expected = expected.rename_axis(None, axis=1)
    pd.testing.assert_frame_equal(read(table), expected, check_column_type=False)


@READERS
def test_a_footer_dtype_wins_over_the_repair(read: Reader) -> None:
    plain = pa.table({"x": _ints(BIG, None)})
    for dtype, text in (("Int64", "Int64"), ("int64[pyarrow]", "int64[pyarrow]")):
        donor = pa.Table.from_pandas(
            pd.DataFrame({"x": pd.array([1], dtype=dtype)}), preserve_index=False
        )
        table = plain.replace_schema_metadata(donor.schema.metadata)
        frame = read(table)
        assert str(frame["x"].dtype) == text and frame["x"].iloc[0] == BIG
    assert str(read(plain)["x"].dtype) == "Int64"


@READERS
def test_a_generated_style_table_has_field_names_and_exact_values(read: Reader) -> None:
    table = pa.table({"a": _ints(1, None), "b": pa.array(["x", "y"])})
    frame = read(table)
    assert list(frame.columns) == ["a", "b"] and frame["a"].iloc[0] == 1
    assert pd.isna(frame["a"].iloc[1]) and frame["b"].tolist() == ["x", "y"]


@READERS
def test_a_forged_widening_record_is_dropped(read: Reader) -> None:
    table = _stored({"d": pa.array([1, 2], pa.int32()).cast(pa.date32())})
    forged = _footer(
        table, lambda b: b.setdefault("attrs", {}).update({WIDENED_ATTR: {"d": "date32[day]"}})
    )
    frame = read(forged)
    assert WIDENED_ATTR not in frame.attrs and widened_columns(frame) == {}


_BAD_FOOTERS: dict[str, Callable[[dict[str, Any]], None]] = {
    "no_name": lambda b: b["columns"][0].pop("name"),
    "columns_not_list": lambda b: b.update(columns={}),
    "index_columns_missing": lambda b: b.pop("index_columns"),
    "empty_numpy_type": lambda b: b["columns"][0].update(numpy_type=[]),
    "unbound_descriptor": lambda b: b["columns"][0].pop("field_name"),
    "unparsable_index_member": lambda b: b.update(index_columns=[5]),
}


@READERS
@pytest.mark.parametrize("case", sorted(_BAD_FOOTERS))
def test_an_unusable_footer_is_refused_before_conversion(
    read: Reader, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(
        pandas_compat, "table_to_pandas_exact_ints", lambda *a, **k: calls.append(1)
    )
    table = _footer(
        _stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="sentinel_id")), _BAD_FOOTERS[case]
    )
    _refused(read, table)
    assert calls == []


def _bad_index_entry(blob: dict[str, Any]) -> None:
    """The index field's own descriptor lacks `pandas_type`, which pyarrow cannot read."""
    for entry in blob["columns"]:
        if entry["field_name"] == "sentinel_id":
            entry.pop("pandas_type")


@READERS
@pytest.mark.parametrize("raw", [b"[]", b'"text"', b"5"])
def test_a_non_dict_footer_is_refused(read: Reader, raw: bytes) -> None:
    _refused(read, pa.table({"x": _ints(BIG, None)}).replace_schema_metadata({b"pandas": raw}))


@READERS
def test_a_bad_entry_for_a_dropped_index_field_is_refused(read: Reader) -> None:
    """The refusal comes from the footer check, not from the kept columns: it also holds when
    the index field is the only field, where nothing else would look at the footer."""
    stored = _stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="sentinel_id"))
    _refused(read, _footer(stored, _bad_index_entry))
    only_index = _footer(stored.select(["sentinel_id"]), _bad_index_entry)
    _refused(read, only_index)
    # No field is left, so the descriptors are all that is read: an unreadable one is still refused.
    _refused(read, _footer(stored.select([]), lambda b: b["columns"][0].pop("name")))


def _bad_index_type(blob: dict[str, Any]) -> None:
    """The stored index descriptor names no usable `numpy_type`."""
    for entry in blob["columns"]:
        if entry["field_name"] == "sentinel_id":
            entry["numpy_type"] = []


@READERS
@pytest.mark.parametrize("shape", [["x", "sentinel_id"], ["sentinel_id"], []])
def test_a_malformed_index_descriptor_is_refused_in_every_shape(
    read: Reader, shape: list[str]
) -> None:
    """Data and index, the index alone, and no field at all: one rule for the footer shape."""
    stored = _stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="sentinel_id"))
    _refused(read, _footer(stored.select(shape), _bad_index_type))


@READERS
def test_a_valid_zero_field_footer_keeps_its_row_count(read: Reader) -> None:
    stored = _stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="sentinel_id"))
    frame = read(stored.select([]))
    assert len(frame) == 2 and list(frame.columns) == []


@READERS
def test_a_footer_extension_dtype_outside_the_registry_is_kept(read: Reader) -> None:
    """`binary[pyarrow]` is a descriptor the footer states and no registry pair offers."""
    frame = pd.DataFrame(
        {"b": pd.array([b"ab", None, b"c"], dtype=pd.ArrowDtype(pa.binary()))},
        index=pd.Index([4, 5, 6], name="sentinel_id"),
    )
    table = pa.Table.from_pandas(frame)
    expected = table.to_pandas().reset_index(drop=True)
    assert expected["b"].dtype == pd.ArrowDtype(pa.binary())
    pd.testing.assert_frame_equal(read(table), expected)


@READERS
def test_a_non_finite_number_in_an_unrelated_footer_key_keeps_the_dtypes(read: Reader) -> None:
    frame = pd.DataFrame(
        {"flag": pd.array([True, None, False], dtype="boolean")},
        index=pd.Index([4, 5, 6], name="sentinel_id"),
    )
    table = _footer(
        pa.Table.from_pandas(frame),
        lambda b: b.update(attributes={"note": float("nan")}),
    )
    expected = table.to_pandas().reset_index(drop=True)
    assert str(expected["flag"].dtype) == "boolean"
    pd.testing.assert_frame_equal(read(table), expected)


class _RefusedError(Exception):
    pass


def _raise(_column: str | None) -> NoReturn:
    raise _RefusedError


def test_the_read_projection_refuses_what_it_cannot_build_and_never_returns_empty() -> None:
    schema = pa.schema([pa.field("x", pa.int64()), pa.field("i", pa.int64())])
    entry = {"name": "x", "field_name": "x", "pandas_type": "int64", "numpy_type": "Int64"}
    blob = {"columns": [entry], "index_columns": ["i"], "attributes": {"k": float("nan")}}
    out = read_projection(schema, blob, ["x"], _raise)
    footer = json.loads(out.metadata[b"pandas"])
    assert out.names == ["x"] and footer["index_columns"] == [] and footer["columns"] == [entry]
    for broken in ({"index_columns": []}, {"columns": [{"name": "x"}], "index_columns": []}):
        with pytest.raises(_RefusedError):
            read_projection(schema, broken, ["x"], _raise)


@READERS
@pytest.mark.parametrize("raw", [b"{not json", b"", b"null", b"[]"])
def test_undecodable_footer_bytes_are_refused(read: Reader, raw: bytes) -> None:
    table = pa.table({"x": _ints(BIG, None)}).replace_schema_metadata({b"pandas": raw})
    _refused(read, table)


def test_an_undecodable_footer_goes_to_the_callers_policy_once() -> None:
    table = pa.table({"x": _ints(BIG, None)}).replace_schema_metadata({b"pandas": b"{not json"})
    calls: list[str | None] = []
    own = reasons.runtime.CYCLIC_WORK_ORDERING

    def refuse(column: str | None) -> NoReturn:
        calls.append(column)
        raise ExecutionError(code=own)

    with pytest.raises(ExecutionError) as caught:
        table_to_pandas_exact(table, on_unrepresentable=refuse)
    assert calls == [None]
    assert caught.value.code == own


@READERS
def test_a_clean_footer_with_bad_level_entries_is_read(read: Reader) -> None:
    for level in ({}, [{}]):
        table = _stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="sentinel_id"))
        frame = read(_footer(table, lambda b, v=level: b.update(column_indexes=v)))
        assert list(frame.columns) == ["x"] and frame["x"].iloc[0] == BIG


@READERS
def test_a_positionally_bound_timezone_descriptor_is_refused(read: Reader) -> None:
    table = pa.table(
        {
            "row_id": _ints(1, 2),
            "event": pa.array([1, 2], pa.timestamp("ns", "America/New_York")),
        }
    )

    def change(blob: dict[str, Any]) -> None:
        blob["index_columns"] = ["row_id"]
        blob["columns"] = [
            {
                "name": "row_id",
                "field_name": "row_id",
                "pandas_type": "int64",
                "numpy_type": "int64",
                "metadata": None,
            },
            {
                "name": "event",
                "pandas_type": "datetimetz",
                "numpy_type": "datetime64[ns]",
                "metadata": {"timezone": "UTC"},
            },
        ]

    base = _stored({"x": _ints(1, 2)})
    table = table.replace_schema_metadata(base.schema.metadata)
    _refused(read, _footer(table, change))


def test_the_boundary_marker_and_the_extra_column_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    assert table_to_pandas_exact.__decoy_refusal_boundary__ is True  # type: ignore[attr-defined]
    table = _stored({"x": _ints(BIG, None)})
    monkeypatch.setattr(
        pandas_compat,
        "table_to_pandas_exact_ints",
        lambda *a, **k: pd.DataFrame({"x": [1, 2], "extra": [3, 4]}),
    )
    for read in (table_to_pandas_exact, generated_table_to_pandas):
        _refused(read, table)


@READERS
def test_foreign_conversion_errors_become_the_coded_refusal(
    read: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = _stored({"x": _ints(BIG, None)})

    def boom(*a: Any, **k: Any) -> None:
        raise TypeError("sentinel-text-7731")

    monkeypatch.setattr(pandas_compat, "table_to_pandas_exact_ints", boom)
    try:
        raise MemoryError("inherited-sentinel-4412")
    except MemoryError:
        exc = _refused(read, table)
    assert exc.column is None and "sentinel" not in str(exc)

    def out_of_memory(*a: Any, **k: Any) -> None:
        raise MemoryError("conversion-sentinel-9910")

    monkeypatch.setattr(pandas_compat, "table_to_pandas_exact_ints", out_of_memory)
    with pytest.raises(MemoryError) as caught:
        read(table)
    assert "sentinel" not in str(caught.value) and caught.value.__cause__ is None


@READERS
def test_an_out_of_range_date_names_its_physical_column(read: Reader) -> None:
    bad = pa.array([253402300800000, 0], pa.int64()).cast(pa.date64())
    exc = _refused(read, _stored({"dob": bad, "x": _ints(1, 2)}, pd.Index([1, 2], name="row_id")))
    assert exc.column == "dob"
    assert "253402300800000" not in str(exc) and "2534023" not in str(exc)


@READERS
def test_the_converted_table_carries_no_index_descriptor(
    read: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []
    real = pandas_compat.table_to_pandas_exact_ints

    def spy(table: pa.Table, *args: Any, **kwargs: Any) -> Any:
        seen.append(json.loads(table.schema.metadata[b"pandas"]))
        assert "row_id" not in table.schema.names
        return real(table, *args, **kwargs)

    monkeypatch.setattr(pandas_compat, "table_to_pandas_exact_ints", spy)
    read(_stored({"x": _ints(BIG, None)}, pd.Index([1, 2], name="row_id")))
    (blob,) = seen
    assert blob["index_columns"] == []
    assert [c["field_name"] for c in blob["columns"]] == ["x"]


@READERS
def test_a_struct_integer_beside_a_null_stays_exact(read: Reader) -> None:
    column = pa.array([{"id": BIG}, {"id": None}], pa.struct([("id", pa.int64())]))
    frame = read(pa.table({"s": column}))
    assert frame["s"].iloc[0]["id"] == BIG and frame["s"].iloc[1]["id"] is None


@READERS
def test_a_stale_string_descriptor_over_a_physical_integer_keeps_the_digits(read: Reader) -> None:
    donor = pa.Table.from_pandas(
        pd.DataFrame({"x": pd.array(["a", None], dtype="string")}), preserve_index=False
    )
    table = pa.table({"x": _ints(BIG, None)}).replace_schema_metadata(donor.schema.metadata)
    frame = read(table)
    assert frame["x"].iloc[0] == BIG and pd.isna(frame["x"].iloc[1])


@READERS
def test_a_column_appended_without_a_descriptor_is_read(read: Reader) -> None:
    table = _stored({"x": _ints(1, 2)}, pd.Index([5, 6], name="row_id"))
    table = table.append_column("extra", _ints(BIG, None))
    frame = read(table)
    assert list(frame.columns) == ["x", "extra"]
    assert frame["extra"].iloc[0] == BIG and pd.isna(frame["extra"].iloc[1])


@READERS
def test_two_fields_named_like_the_stored_index_are_refused(read: Reader) -> None:
    base = _stored({"x": _ints(1, 2)}, pd.Index([5, 6], name="row_id"))
    doubled = pa.Table.from_arrays(
        [base["x"], base["row_id"], base["row_id"]],
        names=["x", "row_id", "row_id"],
        metadata=base.schema.metadata,
    )
    _refused(read, doubled)


@READERS
def test_a_nested_reread_refusal_names_the_physical_column(
    read: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(array: Any, *, on_unrepresentable: Callable[[str], Any], **kw: Any) -> Any:
        on_unrepresentable(kw["name"])

    monkeypatch.setattr(pandas_compat, "arrow_to_series", failing)
    table = pa.table({"nest": pa.array([{"id": BIG}, {"id": None}])})
    exc = _refused(read, table)
    assert exc.column == "nest" and str(BIG) not in str(exc)


def _installed(kind: pa.DataType) -> pa.Array | None:
    """Physical Arrow values with a valid edge value and a null, built directly."""
    if pa.types.is_integer(kind):
        top = int(2 ** (kind.bit_width - (0 if pa.types.is_unsigned_integer(kind) else 1)) - 1)
        return pa.array([top, None, 0], kind)
    if pa.types.is_floating(kind):
        return pa.array([float("nan"), 4.0, None], kind)
    if pa.types.is_boolean(kind):
        return pa.array([True, None, False])
    if pa.types.is_string(kind) or pa.types.is_large_string(kind):
        return pa.array(["a", None, ""], kind)
    if pa.types.is_timestamp(kind) or pa.types.is_duration(kind):
        return pa.array([-(2**63), 0, None], pa.int64()).cast(kind)
    if pa.types.is_date32(kind):
        return pa.array([0, None, 1], pa.int32()).cast(kind)
    return None


_KINDS = [
    pa.int8(), pa.int16(), pa.int32(), pa.int64(),
    pa.uint8(), pa.uint16(), pa.uint32(), pa.uint64(),
    pa.float32(), pa.float64(), pa.bool_(), pa.string(), pa.large_string(),
    pa.timestamp("ns"), pa.timestamp("us"), pa.timestamp("ns", "UTC"),
    pa.duration("ns"), pa.date32(),
]  # fmt: skip


@READERS
def test_every_registry_pair_reads_as_a_plain_read_does(read: Reader) -> None:
    """E-AT21: each registry descriptor over physical values, after a stored index."""
    from decoy_engine._pandas_meta import column_metadata, pairs_for

    checked = 0
    for kind in _KINDS:
        values = _installed(kind)
        assert values is not None, kind
        for pandas_type, numpy_type in pairs_for(kind):
            entry = {
                "name": "v", "field_name": "v", "pandas_type": pandas_type,
                "numpy_type": numpy_type, "metadata": column_metadata(kind),
            }  # fmt: skip
            base = _stored({"v": values}, pd.Index([5, 6, 7], name="row_id"))
            table = _footer(base, lambda b, e=entry: b["columns"].__setitem__(0, e))
            try:
                oracle = table.to_pandas().reset_index(drop=True)
            except Exception:  # a pair this pyarrow cannot read is not a read to compare
                continue
            oracle = oracle.rename_axis(None, axis=1)
            frame = read(table)
            checked += 1
            plain_int = pa.types.is_integer(kind) and numpy_type == str(kind)
            if plain_int:
                got = [None if pd.isna(v) else v for v in frame["v"].tolist()]
                assert got == values.to_pylist(), (kind, numpy_type)
            else:
                pd.testing.assert_frame_equal(frame, oracle, check_column_type=False)
    assert checked > 40
