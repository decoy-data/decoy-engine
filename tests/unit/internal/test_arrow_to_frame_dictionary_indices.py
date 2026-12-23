"""PF-1: a dictionary with unsigned 64-bit indices converts the same on every pyarrow.

pyarrow 24 raised `ArrowTypeError` while converting such a column to pandas and pyarrow 26
converts it. pandas keeps no Arrow index type, so the conversion boundary recasts the index to
int64 and both stacks give the result of a signed-index twin.
"""

from __future__ import annotations

from typing import NoReturn

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._strategies._redact import _FRAME_DTYPES
from decoy_engine.internal.pandas_compat import (
    arrow_to_frame,
    arrow_to_frame_pair,
    arrow_to_series,
    exact_int_types_mapper,
    widened_columns,
)


class _RefusedError(Exception):
    def __init__(self, column: str | None) -> None:
        super().__init__("refused")
        self.column = column


def _refuse(column: str | None) -> NoReturn:
    raise _RefusedError(column) from None


def _dictionary(index_type: pa.DataType) -> pa.Array:
    return pa.DictionaryArray.from_arrays(pa.array([0, 1, None], index_type), pa.array(["a", "b"]))


def _twin() -> pa.Array:
    return _dictionary(pa.int32())


def test_a_table_with_a_uint64_dictionary_converts_like_its_twin() -> None:
    table = pa.table({"ok": [1, 2, 3], "x": _dictionary(pa.uint64())})
    twin = pa.table({"ok": [1, 2, 3], "x": _twin()})
    got = arrow_to_frame(table, on_unrepresentable=_refuse)
    pd.testing.assert_frame_equal(got, arrow_to_frame(twin, on_unrepresentable=_refuse))


def test_a_uint64_dictionary_series_converts_like_its_twin() -> None:
    got = arrow_to_series(_dictionary(pa.uint64()), on_unrepresentable=_refuse, name="x")
    pd.testing.assert_series_equal(
        got, arrow_to_series(_twin(), on_unrepresentable=_refuse, name="x")
    )
    assert got.tolist()[:2] == ["a", "b"] and got.isna().tolist()[2]


@pytest.mark.parametrize("index_type", [pa.int8(), pa.int32(), pa.uint8(), pa.uint32()])
def test_other_index_types_still_convert(index_type: pa.DataType) -> None:
    frame = arrow_to_frame(pa.table({"x": _dictionary(index_type)}), on_unrepresentable=_refuse)
    assert list(frame["x"].astype(object).where(frame["x"].notna(), None)) == ["a", "b", None]


def _integer_dictionary() -> pa.Array:
    return pa.DictionaryArray.from_arrays(
        pa.array([0, 1, None], pa.uint64()), pa.array([10, 20], pa.int64())
    )


def _arrow_int_mapper(arrow_type: pa.DataType) -> pd.api.extensions.ExtensionDtype | None:
    return pd.ArrowDtype(pa.int64()) if pa.types.is_dictionary(arrow_type) else None


def _stored_int64_pyarrow_metadata() -> dict[bytes, bytes]:
    frame = pd.DataFrame({"x": pd.array([1, 2, None], dtype="int64[pyarrow]")})
    return pa.Table.from_pandas(frame).schema.metadata


def test_a_mapper_that_selects_an_extension_dtype_still_converts() -> None:
    table = pa.table({"x": _integer_dictionary()})
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, types_mapper=_arrow_int_mapper)
    assert frame["x"].tolist()[:2] == [10, 20] and frame["x"].isna().tolist()[2]
    series = arrow_to_series(
        _integer_dictionary(), on_unrepresentable=_refuse, types_mapper=_arrow_int_mapper, name="x"
    )
    assert series.tolist()[:2] == [10, 20]


def test_a_stored_extension_dtype_still_converts() -> None:
    table = pa.table({"x": _integer_dictionary()}).replace_schema_metadata(
        _stored_int64_pyarrow_metadata()
    )
    frame = arrow_to_frame(table, on_unrepresentable=_refuse)
    assert str(frame["x"].dtype) == "int64[pyarrow]"
    assert frame["x"].tolist()[:2] == [10, 20]


def test_a_stored_extension_dtype_is_ignored_with_ignore_metadata() -> None:
    table = pa.table({"x": _integer_dictionary()}).replace_schema_metadata(
        _stored_int64_pyarrow_metadata()
    )
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, ignore_metadata=True)
    assert isinstance(frame["x"].dtype, pd.CategoricalDtype)
    assert frame["x"].astype(object).where(frame["x"].notna(), None).tolist() == [10, 20, None]


def test_r1_a_stored_index_column_converts_like_its_twin() -> None:
    """Codex round 2, finding 1: the stored pandas footer names `x` as an index."""
    frame = pd.DataFrame(
        {"y": [1, 2, 3]}, index=pd.Index(pd.array([10, 20, 20], dtype="int64[pyarrow]"), name="x")
    )
    meta = pa.Table.from_pandas(frame).schema.metadata
    dictionary = pa.array([10, 20], pa.int64())

    def build(index_type: pa.DataType) -> pa.Table:
        indices = pa.array([0, 1, 1], index_type)
        x = pa.DictionaryArray.from_arrays(indices, dictionary)
        return pa.table({"y": [1, 2, 3], "x": x}).replace_schema_metadata(meta)

    got = arrow_to_frame(build(pa.uint64()), on_unrepresentable=_refuse)
    pd.testing.assert_frame_equal(
        got, arrow_to_frame(build(pa.int32()), on_unrepresentable=_refuse)
    )


_REFUSED_MAPPERS = {
    "categorical": lambda _t: pd.CategoricalDtype(),
    "uint64_keyed_ordered_categorical": lambda t: (
        pd.CategoricalDtype(["b", "a"], ordered=True)
        if t == pa.dictionary(pa.uint64(), pa.string())
        else None
    ),
    "sparse": lambda _t: pd.SparseDtype("int64", 0),
    "signed_keyed_only": lambda t: (
        pd.CategoricalDtype(["b", "a"], ordered=True)
        if t == pa.dictionary(pa.int64(), pa.string())
        else None
    ),
}


@pytest.mark.parametrize("mapper", _REFUSED_MAPPERS.values(), ids=_REFUSED_MAPPERS.keys())
def test_a_non_arrow_claim_on_a_uint64_dictionary_is_refused(mapper: object) -> None:
    array = _dictionary(pa.uint64())
    table = pa.table({"x": array})
    with pytest.raises(TypeError, match="types_mapper must return None or a pandas ArrowDtype"):
        arrow_to_series(array, on_unrepresentable=_refuse, types_mapper=mapper, name="x")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="types_mapper must return None or a pandas ArrowDtype"):
        arrow_to_frame(table, on_unrepresentable=_refuse, types_mapper=mapper)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="types_mapper must return None or a pandas ArrowDtype"):
        arrow_to_frame_pair(table, table, on_unrepresentable=_refuse, types_mapper=mapper)  # type: ignore[arg-type]


def _mixed_table(index_type: pa.DataType) -> pa.Table:
    return pa.table({"d": _dictionary(index_type), "n": pa.array([1, 2, None], pa.int64())})


@pytest.mark.parametrize("mapper", [exact_int_types_mapper, _FRAME_DTYPES.get])
def test_real_mappers_convert_a_uint64_dictionary_like_the_twin(mapper: object) -> None:
    got = arrow_to_frame(_mixed_table(pa.uint64()), on_unrepresentable=_refuse, types_mapper=mapper)  # type: ignore[arg-type]
    want = arrow_to_frame(_mixed_table(pa.int64()), on_unrepresentable=_refuse, types_mapper=mapper)  # type: ignore[arg-type]
    pd.testing.assert_frame_equal(got, want)
    series = arrow_to_series(
        _dictionary(pa.uint64()), on_unrepresentable=_refuse, types_mapper=mapper, name="x"
    )  # type: ignore[arg-type]
    pd.testing.assert_series_equal(
        series,
        arrow_to_series(
            _dictionary(pa.int64()), on_unrepresentable=_refuse, types_mapper=mapper, name="x"
        ),  # type: ignore[arg-type]
    )


class _EmptyOverrides(dict):  # type: ignore[type-arg]
    """A falsey mapper that still answers: pyarrow skips it, so the boundary must too."""

    def __call__(self, typ: pa.DataType) -> object:
        return self.get(typ, pd.ArrowDtype(typ))


def test_a_falsey_mapper_is_treated_as_no_mapper() -> None:
    got = arrow_to_series(
        _dictionary(pa.uint64()),
        on_unrepresentable=_refuse,
        types_mapper=_EmptyOverrides(),
        name="x",
    )  # type: ignore[arg-type]
    pd.testing.assert_series_equal(
        got, arrow_to_series(_twin(), on_unrepresentable=_refuse, name="x")
    )


@pytest.mark.parametrize("mapper", [exact_int_types_mapper, _FRAME_DTYPES.get])
def test_real_mappers_on_a_signed_dictionary_are_not_refused(mapper: object) -> None:
    arrow_to_frame(_mixed_table(pa.int64()), on_unrepresentable=_refuse, types_mapper=mapper)  # type: ignore[arg-type]


def test_r3_the_widening_probe_does_not_blame_the_dictionary() -> None:
    """Codex round 2, finding 2: only the time column is widened."""
    tick = pa.array([1, None, None], pa.int64()).cast(pa.time64("ns"))
    table = pa.table({"x": _integer_dictionary(), "t": tick}).replace_schema_metadata(
        _stored_int64_pyarrow_metadata()
    )
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, widen=True)
    assert str(frame["x"].dtype) == "int64[pyarrow]"
    assert frame["x"].tolist()[:2] == [10, 20]
    assert dict(widened_columns(frame)) == {"t": "time64[ns]"}


def test_r5_chunks_with_different_dictionaries_convert_like_the_twin() -> None:
    def chunks(index_type: pa.DataType) -> pa.ChunkedArray:
        def one(idx: list[int | None], values: list[str]) -> pa.Array:
            return pa.DictionaryArray.from_arrays(pa.array(idx, index_type), pa.array(values))

        parts = [
            one([0, 1, None], ["a", "b"]),
            one([], ["c"]),
            one([1, 0], ["d", "e"]),
            one([0, 1, 1, 0], ["f", "g"]).slice(1, 2),
        ]
        return pa.chunked_array(parts)

    got = arrow_to_series(chunks(pa.uint64()), on_unrepresentable=_refuse, name="x")
    want = arrow_to_series(chunks(pa.int32()), on_unrepresentable=_refuse, name="x")
    pd.testing.assert_series_equal(got, want)


def test_a_zero_chunk_uint64_dictionary_converts() -> None:
    empty = pa.chunked_array([], type=pa.dictionary(pa.uint64(), pa.string()))
    assert len(arrow_to_series(empty, on_unrepresentable=_refuse, name="x")) == 0


def test_r6_an_ordered_dictionary_keeps_its_order() -> None:
    ordered = pa.DictionaryArray.from_arrays(
        pa.array([0, 1, None], pa.uint64()), pa.array(["a", "b"]), ordered=True
    )
    got = arrow_to_series(ordered, on_unrepresentable=_refuse, name="x")
    assert got.dtype.ordered is True
    assert got.astype(object).where(got.notna(), None).tolist() == ["a", "b", None]


def test_r7_a_pair_with_a_uint64_source_and_an_int32_output_converts_and_compares() -> None:
    source = pa.table({"x": _dictionary(pa.uint64())})
    output = pa.table({"x": _dictionary(pa.int32())})
    left, right = arrow_to_frame_pair(source, output, on_unrepresentable=_refuse)
    pd.testing.assert_frame_equal(left, right)


def test_c1_an_index_past_the_int64_range_is_refused_with_the_column_only() -> None:
    bad = pa.DictionaryArray.from_arrays(
        pa.array([0, 2**63], pa.uint64()), pa.array(["a", "b"]), safe=False
    )
    with pytest.raises(_RefusedError) as caught:
        arrow_to_frame(pa.table({"x": bad}), on_unrepresentable=_refuse)
    assert caught.value.column == "x"


def _nested(kind: str) -> pa.Array:
    inner = _dictionary(pa.uint64())
    if kind == "list":
        return pa.ListArray.from_arrays(pa.array([0, 1, 2, 3], pa.int32()), inner.slice(0, 3))
    return pa.StructArray.from_arrays([inner], ["d"])


@pytest.mark.parametrize("kind", ["list", "struct"])
def test_c2_a_nested_uint64_dictionary_is_not_touched(kind: str) -> None:
    from decoy_engine.internal.arrow_meta_prep import signed_dictionary_indices

    table = pa.table({"x": _nested(kind)})
    assert signed_dictionary_indices(table) is table
    assert arrow_to_frame(table, on_unrepresentable=_refuse)["x"].shape == (3,)


def test_c3_a_table_without_a_uint64_dictionary_is_returned_as_is() -> None:
    from decoy_engine.internal.arrow_meta_prep import signed_dictionary_indices

    table = pa.table(
        {
            "a": [1, 2],
            "x": pa.DictionaryArray.from_arrays(pa.array([0, 1], pa.int8()), pa.array(["a", "b"])),
        }
    )
    assert signed_dictionary_indices(table) is table


@pytest.mark.parametrize("source", ["table", "batch"])
def test_c3_a_named_uint64_column_keeps_its_series_name(source: str) -> None:
    def named(index_type: pa.DataType) -> pa.Array:
        table = pa.table({"customer": _dictionary(index_type)})
        return (table if source == "table" else table.to_batches()[0]).column(0)

    got = arrow_to_series(named(pa.uint64()), on_unrepresentable=_refuse)
    want = arrow_to_series(named(pa.int32()), on_unrepresentable=_refuse)
    assert got.name == want.name == "customer"
    pd.testing.assert_series_equal(got, want)
    assert list(got.to_frame().columns) == ["customer"]


def test_c3_a_named_uint64_column_keeps_its_frame_label() -> None:
    table = pa.table({"customer": _dictionary(pa.uint64())})
    twin = pa.table({"customer": _dictionary(pa.int32())})
    got = arrow_to_frame(table, on_unrepresentable=_refuse)
    pd.testing.assert_frame_equal(got, arrow_to_frame(twin, on_unrepresentable=_refuse))


def test_c3_a_mapper_keyed_by_the_uint64_type_is_asked_about_the_source_type() -> None:
    seen: list[pa.DataType] = []
    claimed = pa.dictionary(pa.uint64(), pa.string())

    def mapper(arrow_type: pa.DataType) -> pd.api.extensions.ExtensionDtype | None:
        seen.append(arrow_type)
        return pd.ArrowDtype(arrow_type) if arrow_type == claimed else None

    table = pa.table({"u": _dictionary(pa.uint64()), "s": _dictionary(pa.int32())})
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, types_mapper=mapper)
    assert claimed in seen
    assert frame["u"].dtype == pd.ArrowDtype(claimed)
    assert isinstance(frame["s"].dtype, pd.CategoricalDtype)


def test_c3_arrow_dtype_mapper_keeps_the_uint64_index_type() -> None:
    table = pa.table({"customer": _dictionary(pa.uint64())})
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, types_mapper=pd.ArrowDtype)
    assert frame["customer"].dtype == pd.ArrowDtype(table.schema.field("customer").type)
