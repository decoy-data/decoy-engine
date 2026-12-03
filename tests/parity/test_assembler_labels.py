"""ASSEMBLER-LABELS: the output assembler maps a frame column to its source Arrow field by
position, never by the pandas display label.

A source written from a frame with integer labels, tuple labels (a MultiIndex) or labels that
read the same after `str()` comes back from `to_pandas()` under those labels, while the Arrow
fields keep their string names. The full-frame route must still write each carried column from
the field at its own position, with the stored type.

Plan: docs/plans/2026-11-27-date-range-sentinel.md, row ASSEMBLER-LABELS.
"""

from __future__ import annotations

import decimal
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from tests.parity import _d2b_shapes as s
from tests.parity._d1a_hash_data import column_seed
from tests.unit.profile.test_widened_profile import _relabelled

_D = decimal.Decimal

_TYPES = (pa.int64(), pa.decimal128(12, 2), pa.int16())
_ROWS = [[1, _D("1.10"), 7], [2, _D("2.20"), 8], [3, None, None]]

_LABELS: dict[str, Any] = {
    "integer": [1, 2, 3],
    "tuple": pd.MultiIndex.from_tuples([("a", "x"), ("a", "y"), ("b", "x")]),
}


def _source(labels: Any) -> pa.Table:
    """A table written from a frame with these column labels, so it carries pandas metadata,
    holding column types the pandas conversion would not keep. The default index handling is what
    makes pyarrow store the label type, so `to_pandas()` gives the labels back."""
    frame = pd.DataFrame(_ROWS, columns=labels)
    written = pa.Table.from_pandas(frame)
    schema = pa.schema(
        [pa.field(n, t) for n, t in zip(written.schema.names, _TYPES, strict=True)],
        metadata=written.schema.metadata,
    )
    return written.cast(schema)


def test_full_frame_carries_a_relabelled_field_with_its_stored_type() -> None:
    """Field `foo` carries the pandas label `logical`: a passthrough on `logical` writes field
    `foo` as stored. Integer and tuple labels reach the projection check as non-strings, which
    fails before assembly on main too (logged for V2), so those are tested at the assembler."""
    source = _relabelled(pa.array([_D("1.10"), None], pa.decimal128(12, 2)))
    columns = {"logical": s.passthrough(), "n": s.passthrough()}
    plan = s.make_plan({"T": s.table_seed(columns)})
    out = s.run_full(s.Shape(plan, s.graph(), {"T": source})).outputs["T"]
    assert out.schema.names == ["foo", "n"]
    assert out.schema.field("foo").type == pa.decimal128(12, 2)
    assert out.column("foo").to_pylist() == [_D("1.10"), None]


@pytest.mark.parametrize("kind", list(_LABELS))
def test_assembler_maps_labels_by_position(kind: str) -> None:
    """The helper alone: the frame the full-frame route holds, the untouched set it names."""
    source = _source(_LABELS[kind])
    frame = source.to_pandas()
    out = table_from_pandas_keeping_source_types(frame, source, list(frame.columns))
    assert out.schema.names == source.schema.names
    for i in range(3):
        assert out.schema.field(i).type == _TYPES[i]
        assert out.column(i).to_pylist() == source.column(i).to_pylist()


def test_a_changed_column_does_not_take_a_neighbour_field() -> None:
    """Only the third column changed: the first two keep their source field and type."""
    source = _source(_LABELS["integer"])
    frame = source.to_pandas()
    assert list(frame.columns) == [1, 2, 3]
    frame[3] = ["x", "y", "z"]
    out = table_from_pandas_keeping_source_types(frame, source, [1, 2])
    assert out.column(0).to_pylist() == [1, 2, 3]
    assert out.schema.field(1).type == pa.decimal128(12, 2)
    assert out.column(2).to_pylist() == ["x", "y", "z"]


def test_a_redacted_column_whose_label_is_not_its_field_name_stays_redacted() -> None:
    """Field `foo` carries the pandas label `logical`, which is the name the plan uses. The
    redaction on `logical` must reach field `foo`, not leave the source column in place."""
    source = _relabelled(pa.array(["sample-a", "sample-b"]))
    columns = {"logical": column_seed("redact", namespace=None), "n": s.passthrough()}
    plan = s.make_plan({"T": s.table_seed(columns)})
    out = s.run_full(s.Shape(plan, s.graph(), {"T": source})).outputs["T"]
    assert out.schema.names == ["foo", "n"]
    assert out.column("foo").to_pylist() == ["REDACTED", "REDACTED"]
    assert out.column("n").to_pylist() == [0, 1]


def test_a_redacted_relabelled_column_stays_redacted_on_the_sequential_route() -> None:
    source = _relabelled(pa.array(["sample-a", "sample-b"]))
    columns = {"logical": column_seed("redact", namespace=None), "n": s.passthrough()}
    plan = s.make_plan({"T": s.table_seed(columns)})
    out = s.run_seq(s.Shape(plan, s.graph(), {"T": source})).outputs["T"]
    assert out.schema.names == ["foo", "n"]
    assert out.column("foo").to_pylist() == ["REDACTED", "REDACTED"]


def test_a_field_name_in_the_untouched_set_is_refused() -> None:
    """`foo` is a field name, not a frame label: carrying it would copy the source column over
    whatever rule changed `logical`."""
    source = _relabelled(pa.array(["sample-a", "sample-b"]))
    frame = source.to_pandas()
    assert list(frame.columns) == ["logical", "n"]
    with pytest.raises(ExecutionError) as caught:
        table_from_pandas_keeping_source_types(frame, source, {"foo", "n"})
    assert caught.value.code == reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH


def _colliding_source() -> pa.Table:
    """Two fields both named "1": the labels 1 and "1" read the same after `str()`."""
    return pa.table(
        {"a": pa.array([1, 2, 3], pa.int64()), "b": pa.array([_D("1.10")] * 3, _TYPES[1])}
    ).rename_columns(["1", "1"])


def test_colliding_names_are_refused_not_mixed_up() -> None:
    """A name lookup cannot tell the two fields apart, so the assembler refuses with counts."""
    source = _colliding_source()
    frame = pd.DataFrame({0: [1, 2, 3], 1: [_D("1.10")] * 3}).set_axis([1, "1"], axis=1)
    with pytest.raises(ExecutionError) as caught:
        table_from_pandas_keeping_source_types(frame, source, ["1"])
    assert caught.value.code == reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH


def test_full_frame_refuses_colliding_names_before_any_output() -> None:
    source = _colliding_source()
    plan = s.make_plan({"T": s.table_seed({"1": s.passthrough()})})
    with pytest.raises(Exception, match="duplicated field name"):
        s.run_full(s.Shape(plan, s.graph(), {"T": source}))


def test_a_row_count_mismatch_is_still_refused() -> None:
    source = _source(_LABELS["integer"])
    frame = source.to_pandas().iloc[:2]
    with pytest.raises(ExecutionError) as caught:
        table_from_pandas_keeping_source_types(frame, source, source.schema.names)
    assert "2 rows" in str(caught.value)


def test_a_column_order_mismatch_is_still_refused() -> None:
    source = _source(_LABELS["integer"])
    frame = source.to_pandas()[[2, 1, 3]]
    assert list(frame.columns) == [2, 1, 3]
    with pytest.raises(ExecutionError):
        table_from_pandas_keeping_source_types(frame, source, [])
