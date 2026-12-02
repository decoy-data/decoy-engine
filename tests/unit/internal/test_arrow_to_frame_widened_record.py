"""DATE-SHIFT-TYPED S1b-2b: the widened record is keyed by the returned frame's own label.

The build-time checks of plan section 4.3 sit first; the memory rule (AT-5), the out-of-day
cells (AT-6) and the positional record cells (AT-16 to AT-22) follow.
"""

from __future__ import annotations

import json
import traceback
from typing import Any, NoReturn, get_args

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._pandas_meta import WIDENED_ATTR
from decoy_engine.fileaccess import is_memory_failure
from decoy_engine.internal.arrow_widening import WIDENABLE
from decoy_engine.internal.pandas_compat import (
    WidenedTypeName,
    arrow_to_frame,
    arrow_to_frame_pair,
    arrow_to_series,
    widened_columns,
    widened_type,
)

FAR = 2_932_897  # 10000-01-01
DAY = 86_400 * 10**9


class _RefusedError(Exception):
    def __init__(self, column: str | None) -> None:
        super().__init__(f"column {column}")
        self.column = column


def _refuse(column: str | None) -> NoReturn:
    raise _RefusedError(column) from None


def _date32(*days: int | None) -> pa.Array:
    return pa.array(days, pa.int32()).cast(pa.date32())


def _footer(table: pa.Table) -> dict[str, Any]:
    return json.loads((table.schema.metadata or {})[b"pandas"])


def _with_footer(table: pa.Table, meta: dict[str, Any]) -> pa.Table:
    return table.replace_schema_metadata({b"pandas": json.dumps(meta).encode()})


def _relabelled(field: str, label: str, values: pa.Array) -> pa.Table:
    """Field `field` holding `values` whose pandas footer names it `label`."""
    table = pa.Table.from_pandas(
        pd.DataFrame({label: list(range(len(values))), "n": list(range(len(values)))}),
        preserve_index=False,
    )
    meta = _footer(table)
    for entry in meta["columns"]:
        if entry["field_name"] == label:
            entry["field_name"] = field
    table = table.rename_columns([field if n == label else n for n in table.column_names])
    table = table.set_column(0, field, values)
    return _with_footer(table, meta)


# ------------------------------------------------------------------ build-time checks (4.3)


def test_build_check_arrow_dtype_keeps_the_footer_labels_and_index() -> None:
    table = _relabelled("foo", "logical", _date32(0, 1))
    real = table.to_pandas()
    probe = table.slice(0, 0).to_pandas(types_mapper=pd.ArrowDtype)
    assert list(real.columns) == list(probe.columns) == ["logical", "n"]
    assert real.index.equals(pd.RangeIndex(2)) and probe.index.equals(pd.RangeIndex(0))
    stored = pa.Table.from_pandas(pd.DataFrame({"v": [1, 2]}, index=pd.Index([7, 8], name="k")))
    assert list(stored.to_pandas().columns) == list(
        stored.slice(0, 0).to_pandas(types_mapper=pd.ArrowDtype).columns
    )


def test_build_check_an_unwidened_date_under_a_caller_mapper_is_not_m_or_m() -> None:
    def mapper(arrow_type: pa.DataType) -> Any:
        return pd.ArrowDtype(arrow_type) if pa.types.is_integer(arrow_type) else None

    frame = pa.table({"d": _date32(0, 1), "i": [1, 2]}).to_pandas(types_mapper=mapper)
    assert frame["d"].dtype.kind not in "mM"


def test_build_check_pandas_has_arrow_dtype() -> None:
    assert hasattr(pd, "ArrowDtype")


# ------------------------------------------------------------------ AT-5 memory rule


def _memory_mapper(arrow_type: pa.DataType) -> Any:
    if pa.types.is_date32(arrow_type):
        raise pa.ArrowInvalid("Unknown error: Wrapping 123456789 failed")
    return None


def _text(exc: BaseException) -> str:
    return "".join(traceback.format_exception(exc)) + repr(exc) + str(exc)


def test_at5_a_widenable_columns_memory_failure_is_not_widened_away() -> None:
    table = pa.table({"d": _date32(FAR, 0), "ok": [1, 2]})
    with pytest.raises(pa.ArrowInvalid) as caught:
        arrow_to_frame(table, on_unrepresentable=_refuse, widen=True, types_mapper=_memory_mapper)
    assert is_memory_failure(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "123456789" not in _text(caught.value)


def test_at5_the_series_memory_failure_is_not_widened_away() -> None:
    with pytest.raises(pa.ArrowInvalid) as caught:
        arrow_to_series(
            _date32(FAR, 0),
            on_unrepresentable=_refuse,
            widen=True,
            types_mapper=_memory_mapper,
            name="d",
        )
    assert is_memory_failure(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "123456789" not in _text(caught.value)


def test_at5_a_non_widenable_columns_memory_text_keeps_the_callback() -> None:
    def mapper(arrow_type: pa.DataType) -> Any:
        if pa.types.is_string(arrow_type):
            raise pa.ArrowInvalid("Unknown error: Wrapping 123456789 failed")
        return None

    table = pa.table({"s": ["a"], "d": _date32(FAR)})
    with pytest.raises(_RefusedError) as caught:
        arrow_to_frame(table, on_unrepresentable=_refuse, widen=True, types_mapper=mapper)
    assert caught.value.column == "s"


# ------------------------------------------------------------------ AT-6 out-of-day and bounds


def _time(*ticks: int | None) -> pa.Table:
    return pa.table({"t": pa.array(ticks, pa.time64("ns"))})


def test_at6_a_time_widens_only_inside_one_day() -> None:
    widened = arrow_to_frame(_time(1, DAY - 1), on_unrepresentable=_refuse, widen=True)
    assert widened_columns(widened) == {"t": "time64[ns]"}
    for ticks in ((1, DAY), (-1, 1)):
        with pytest.raises(_RefusedError) as caught:
            arrow_to_frame(_time(*ticks), on_unrepresentable=_refuse, widen=True)
        assert caught.value.column == "t"


def test_at6_an_all_null_time_converts_as_null_and_a_date_widens_past_9999_only() -> None:
    nulls = arrow_to_frame(_time(None, None), on_unrepresentable=_refuse, widen=True)
    assert nulls["t"].isna().all() and widened_columns(nulls) == {}
    inside = arrow_to_frame(
        pa.table({"d": _date32(0, 2_932_896)}), on_unrepresentable=_refuse, widen=True
    )
    assert widened_columns(inside) == {}
    outside = arrow_to_frame(
        pa.table({"d": _date32(0, FAR)}), on_unrepresentable=_refuse, widen=True
    )
    assert widened_columns(outside) == {"d": "date32[day]"}


# ------------------------------------------------------------------ AT-16 to AT-22


def test_at16_a_relabelled_field_is_recorded_under_the_frame_label() -> None:
    far = arrow_to_frame(
        _relabelled("foo", "logical", _date32(0, FAR)), on_unrepresentable=_refuse, widen=True
    )
    assert list(far.columns) == ["logical", "n"]
    assert widened_columns(far) == {"logical": "date32[day]"}
    twin = arrow_to_frame(
        _relabelled("foo", "logical", _date32(0, 1)), on_unrepresentable=_refuse, widen=True
    )
    assert widened_columns(twin) == {}


def test_at17_a_relabelled_pair_widens_both_sides_under_the_label() -> None:
    source = _relabelled("foo", "logical", _date32(0, FAR))
    output = _relabelled("foo", "logical", _date32(0, 1))
    src, out = arrow_to_frame_pair(source, output, on_unrepresentable=_refuse, widen=True)
    assert str(src["logical"].dtype) == str(out["logical"].dtype) == "datetime64[ms]"
    assert widened_columns(src) == widened_columns(out) == {"logical": "date32[day]"}


def test_at18_ignore_metadata_keeps_the_physical_name() -> None:
    table = _relabelled("foo", "logical", _date32(0, FAR))
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, widen=True, ignore_metadata=True)
    assert list(frame.columns) == ["foo", "n"]
    assert widened_columns(frame) == {"foo": "date32[day]"}


def test_at19_a_numeric_footer_label_survives_as_an_int_key() -> None:
    table = pa.Table.from_pandas(pd.DataFrame({1: [0, 1], 2: [3, 4]}), preserve_index=False)
    meta = _footer(table)
    meta["column_indexes"] = [
        {
            "name": None,
            "field_name": None,
            "pandas_type": "int64",
            "numpy_type": "int64",
            "metadata": None,
        }
    ]
    table = _with_footer(table.set_column(0, "1", _date32(0, FAR)), meta)
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, widen=True)
    assert 1 in frame.columns  # the footer restores the int label; "1" would be the physical name
    assert widened_columns(frame) == {1: "date32[day]"}


def test_at20_a_stored_index_named_like_a_column_is_not_recorded() -> None:
    table = pa.Table.from_pandas(
        pd.DataFrame(
            {"d": pd.to_datetime(["2020-01-01", "2020-01-02"]).astype("datetime64[ms]")},
            index=pd.Index([1, 2], name="idx"),
        )
    )
    meta = _footer(table)
    meta["index_columns"] = ["d_idx"]
    table = table.append_column("d_idx", _date32(0, FAR)).drop(["idx"])
    meta["columns"] = [c for c in meta["columns"] if c["field_name"] != "idx"] + [
        {
            "name": "d",
            "field_name": "d_idx",
            "pandas_type": "date",
            "numpy_type": "object",
            "metadata": None,
        }
    ]
    frame = arrow_to_frame(_with_footer(table, meta), on_unrepresentable=_refuse, widen=True)
    assert list(frame.columns) == ["d"]
    assert widened_columns(frame) == {}
    assert str(frame["d"].dtype).startswith("datetime64")


def test_at21_a_duplicate_label_over_a_widened_column_is_refused() -> None:
    table = pa.table({"a": _date32(0, FAR), "b": [1, 2]})
    meta = _footer(pa.Table.from_pandas(pd.DataFrame({"dup": [0, 1], "dup2": [1, 2]})))
    meta["index_columns"] = []
    for entry, field in zip(meta["columns"], ("a", "b"), strict=True):
        entry.update(name="dup", field_name=field)
    meta["columns"] = [c for c in meta["columns"] if c["field_name"] in ("a", "b")]
    with pytest.raises(_RefusedError) as caught:
        arrow_to_frame(_with_footer(table, meta), on_unrepresentable=_refuse, widen=True)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_at22_the_probe_uses_the_projected_footer() -> None:
    table = pa.Table.from_pandas(
        pd.DataFrame({"d": [0, 1], "x": [1, 2]}), preserve_index=False
    ).set_column(0, "d", _date32(FAR, 0))
    meta = _footer(table)
    for entry in meta["columns"]:
        if entry["field_name"] == "x":
            del entry["numpy_type"]
    selected = _with_footer(table, meta).select(["d"])
    frame = arrow_to_frame(selected, on_unrepresentable=_refuse, widen=True)
    assert list(frame.columns) == ["d"]
    assert widened_columns(frame) == {"d": "date32[day]"}


# ------------------------------------------------------------------ Codex R1 fixes


def test_r1_only_the_positions_that_widened_are_recorded() -> None:
    """A readable `date64` held as an Arrow dtype (kind M) beside a widened `date32`."""

    def mapper(arrow_type: pa.DataType) -> Any:
        return pd.ArrowDtype(arrow_type) if pa.types.is_date64(arrow_type) else None

    near = pa.array([86_400_000, 0], pa.date64())
    table = pa.table({"far": _date32(FAR, 0), "near": near})
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, widen=True, types_mapper=mapper)
    assert frame["near"].dtype.kind == "M"
    assert widened_columns(frame) == {"far": "date32[day]"}


def test_r1_a_whole_table_memory_failure_is_never_followed_by_a_widen_retry() -> None:
    calls: list[int] = []

    def mapper(arrow_type: pa.DataType) -> Any:
        calls.append(1)
        if len(calls) == 1:  # the whole-table attempt under a cap
            raise pa.ArrowInvalid("Unknown error: Wrapping 123456789 failed")
        return None

    table = pa.table({"s": ["a", "b"], "d": _date32(FAR, 0)})
    with pytest.raises(pa.ArrowInvalid) as caught:
        arrow_to_frame(table, on_unrepresentable=_refuse, widen=True, types_mapper=mapper)
    assert is_memory_failure(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "123456789" not in _text(caught.value)


def test_r1_a_memory_failure_in_the_probe_keeps_its_class(monkeypatch: pytest.MonkeyPatch) -> None:
    def exhausted(_arrow_type: pa.DataType) -> Any:
        raise pa.ArrowMemoryError("out of memory")

    monkeypatch.setattr("decoy_engine.internal.pandas_compat.pd.ArrowDtype", exhausted)
    with pytest.raises(MemoryError):
        arrow_to_frame(pa.table({"d": _date32(FAR, 0)}), on_unrepresentable=_refuse, widen=True)


def _null_index_footer() -> pa.Table:
    return pa.table({"d": _date32(FAR)}).replace_schema_metadata(
        {b"pandas": b'{"index_columns": null}'}
    )


def test_r2_a_null_index_columns_footer_is_not_read_when_metadata_is_ignored() -> None:
    frame = arrow_to_frame(
        _null_index_footer(), on_unrepresentable=_refuse, widen=True, ignore_metadata=True
    )
    assert widened_columns(frame) == {"d": "date32[day]"}


def test_r2_a_null_index_columns_footer_fails_as_pyarrow_does_when_it_is_read() -> None:
    # pyarrow itself rejects this footer; the choke point adds no error of its own.
    with pytest.raises(Exception) as native:
        _null_index_footer().to_pandas()
    with pytest.raises(type(native.value)):
        arrow_to_frame(_null_index_footer(), on_unrepresentable=_refuse, widen=True)


# ------------------------------------------------- one registry of widenable types


def _widenable_sample(name: str) -> pa.Table:
    if name == "date32[day]":
        return pa.table({"c": _date32(0, FAR)})
    if name == "date64[ms]":
        return pa.table({"c": pa.array([0, FAR * 86_400_000], pa.date64())})
    return pa.table({"c": pa.array([0, 1], pa.time64("ns"))})


@pytest.mark.parametrize("name", get_args(WidenedTypeName))
def test_registry_every_name_is_eligible_and_survives_the_record_filter(name: str) -> None:
    frame = arrow_to_frame(_widenable_sample(name), on_unrepresentable=_refuse, widen=True)
    assert widened_columns(frame) == {"c": name}
    assert widened_type(frame["c"]) == WIDENABLE[name]
    assert str(widened_type(frame["c"])) == name


def test_registry_a_non_member_is_not_eligible_and_not_in_a_record() -> None:
    table = pa.table({"c": pa.array([0, 1], pa.time64("us"))})
    frame = arrow_to_frame(table, on_unrepresentable=_refuse, widen=True)
    assert widened_columns(frame) == {}
    forged = pd.DataFrame({"c": pd.to_timedelta([0, 1], unit="ns")})
    forged.attrs[WIDENED_ATTR] = {"c": "time64[us]"}
    assert widened_columns(forged) == {}
    assert widened_type(forged["c"]) is None


@pytest.mark.parametrize("bad", [[], {}, 1, None, ("date32[day]",)])
def test_a_record_value_that_is_not_text_gives_an_empty_record(bad: Any) -> None:
    frame = pd.DataFrame({"d": [1, 2]})
    frame.attrs[WIDENED_ATTR] = {"d": bad}
    assert widened_columns(frame) == {}
