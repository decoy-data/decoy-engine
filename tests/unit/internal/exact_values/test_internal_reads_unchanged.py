"""E-AT30: pins of the internal Arrow-to-pandas reads that EXACT-READ must not change.

Green on main before the public exact read exists. Each case records what main returns today for
a path the new `table_to_pandas_exact` must leave alone (FK, transform, NaN-label and
stored-index reads).
"""

from __future__ import annotations

import json
from typing import NoReturn

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.execution._fk_keys import to_pandas_fk_safe
from decoy_engine.execution._transforms_table import to_transform_frame
from decoy_engine.execution.native._kernels_scalar import raw_nan_labels
from decoy_engine.execution.native._operator_params import BucketizeParams
from decoy_engine.execution.pipeline._source_types import _expected_index, empty_frame_for
from decoy_engine.internal.pandas_compat import arrow_to_frame, table_to_pandas_exact_ints

BIG = 2**53 + 1


def _parent() -> pa.Table:
    frame = pd.DataFrame(
        {"id": pd.array([BIG, None, 5], dtype="Int64"), "k": [1, 2, 3]},
        index=pd.Index([10, 20, 30], name="row_id"),
    )
    return pa.Table.from_pandas(frame)


def test_fk_safe_and_exact_ints_keep_the_stored_index() -> None:
    """(a) both internal readers restore the named index and keep `id` exact as Int64."""
    table = _parent()
    for frame in (
        to_pandas_fk_safe(table, {"id"}),
        table_to_pandas_exact_ints(
            table, ["id"], on_unrepresentable=source_column_unrepresentable()
        ),
    ):
        assert list(frame.columns) == ["id", "k"]
        assert frame.index.name == "row_id"
        assert frame.index.tolist() == [10, 20, 30]
        assert str(frame["id"].dtype) == "Int64"
        assert frame["id"].iloc[0] == BIG
        assert str(frame["k"].dtype) == "int64"
        # (b) a formula over the Int64 payload keeps the digits
        assert str(frame["id"].iloc[0]) + "-f" == "9007199254740993-f"


def test_transform_frame_is_indexed_by_row_ordinal() -> None:
    """(c) the transform read drops the stored index for a RangeIndex and keeps exact ints."""
    frame = to_transform_frame(_parent())
    assert list(frame.columns) == ["id", "k"]
    assert frame.index.equals(pd.RangeIndex(3))
    assert frame["id"].iloc[0] == BIG


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("plain", None), ("masked", "nan"), ("arrow", "nan")],
)
def test_raw_nan_labels_follow_the_footer_dtype(kind: str, expected: str | None) -> None:
    """(d) a valid NaN is missing in a plain float column and prints in a nullable one."""
    dtype = {"plain": "float64", "masked": "Float64", "arrow": "double[pyarrow]"}[kind]
    donor = pa.Table.from_pandas(
        pd.DataFrame({"x": pd.array([1.0], dtype=dtype)}), preserve_index=False
    )
    physical = pa.array([float("nan"), 4.0, None], pa.float64())
    table = pa.table({"x": physical}).replace_schema_metadata(donor.schema.metadata)
    sparse = raw_nan_labels(table, "x", BucketizeParams(2.5, "lower", False))
    assert sparse is not None
    assert sparse.positions.to_pylist() == [0]
    assert sparse.labels.to_pylist() == [expected]


def test_expected_index_and_empty_frame_follow_the_stored_index() -> None:
    """(e) the stored-index and stepped-range helpers still build the index to_pandas() gives."""
    stepped = pa.Table.from_pandas(
        pd.DataFrame({"x": [1, 2]}, index=pd.RangeIndex(5, 9, 2, name="r")), preserve_index=None
    )
    assert _expected_index(stepped, []).equals(pd.RangeIndex(5, 9, 2))
    stored = pa.Table.from_pandas(
        pd.DataFrame(
            {"x": [1, 2]}, index=pd.MultiIndex.from_tuples([(1, "a"), (2, "b")], names=["a", "b"])
        )
    )
    empty = empty_frame_for(stored)
    assert list(empty.index.names) == ["a", "b"]
    assert empty.index.tolist() == [(1, "a"), (2, "b")]
    assert empty.shape == (2, 0)


def test_arrow_to_frame_still_propagates_a_raw_error() -> None:
    """(f) a footer that makes pandas raise outside the unrepresentable tuple is not caught.

    A `datetimetz` descriptor with no `metadata` key raises `KeyError` in pyarrow's zone pass;
    `_convert` does not catch it, so the raw exception reaches the caller on main.
    """
    base = pa.Table.from_pandas(
        pd.DataFrame({"x": pd.to_datetime(["2020-01-01"]).tz_localize("UTC")}),
        preserve_index=False,
    )
    blob = json.loads(base.schema.metadata[b"pandas"])
    del blob["columns"][0]["metadata"]
    table = base.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})

    def refuse(column: str | None) -> NoReturn:
        raise AssertionError("main does not reach the callback")

    with pytest.raises(KeyError):
        arrow_to_frame(table, on_unrepresentable=refuse)


def test_a_stored_struct_index_never_becomes_a_data_column() -> None:
    """The nested reread repairs data columns only; a stored index keeps pandas' own read."""
    base = pa.Table.from_pandas(pd.DataFrame({"x": [1, 2]}, index=pd.Index([0, 0], name="row_id")))
    struct = pa.array([{"id": BIG}, {"id": None}], pa.struct([("id", pa.int64())]))
    position = base.schema.get_field_index("row_id")
    table = base.set_column(position, base.schema.field("row_id").with_type(struct.type), struct)
    plain_index = table.to_pandas().index.tolist()
    for frame in (to_pandas_fk_safe(table, set()), to_transform_frame(table)):
        assert list(frame.columns) == ["x"]
    assert to_pandas_fk_safe(table, set()).index.tolist() == plain_index
