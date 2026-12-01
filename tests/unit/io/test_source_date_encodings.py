"""AT-M6 and the type gate, at the function: what `check_source_dates` refuses and admits.

Nothing here runs a route. Each case builds one table, names the columns a date strategy reads,
and checks the typed refusal, its exact text and that no source value or metadata detail leaks.
"""

from __future__ import annotations

import json
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.io import (
    SourceDateTypeUnsupportedError,
    SourceDateUnrepresentableError,
    check_source_dates,
)

_DAY_MS = 86_400_000
_FIX = {
    "dictionary": (
        "A date strategy reads this column, and it is dictionary-encoded. "
        "Cast it to a plain date or timestamp column."
    ),
    "pandas_metadata": (
        "The pandas metadata stored with this table would change this column or cannot be read. "
        "Remove or rewrite the pandas metadata, or cast the column to the zoned timestamp type "
        "the metadata names."
    ),
    "date64_time_of_day": (
        "A date strategy reads this column, and it holds a time of day. "
        "Cast it to a plain date32 or timestamp column."
    ),
}


def _text(kind: str, where: str = "Table 't' column 'c'") -> str:
    return f"[{reasons.runtime.SOURCE_DATE_TYPE_UNSUPPORTED}] {where}. {_FIX[kind]}"


def _with_pandas(table: pa.Table, *entries: dict[str, Any]) -> pa.Table:
    blob = {"index_columns": [], "column_indexes": [], "columns": list(entries)}
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def _entry(name: str, pandas_type: str, numpy_type: str, metadata: Any = None) -> dict[str, Any]:
    return {
        "name": name,
        "field_name": name,
        "pandas_type": pandas_type,
        "numpy_type": numpy_type,
        "metadata": metadata,
    }


def _refusal(table: pa.Table | pa.RecordBatch, read: set[str]) -> SourceDateTypeUnsupportedError:
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        check_source_dates(table, table="t", date_read=read)
    exc = caught.value
    assert exc.__cause__ is None
    assert exc.__context__ is None
    return exc


def _dictionary(rows: int) -> pa.Table:
    entries = pa.array([18262, 2_932_896], pa.int32()).cast(pa.date32())
    indices = pa.array([i % 2 for i in range(rows)], pa.int8())
    return pa.table({"c": pa.DictionaryArray.from_arrays(indices, entries)})


def _date64(values: list[int | None]) -> pa.Table:
    return pa.table({"c": pa.array(values, pa.int64()).cast(pa.date64())})


def _zone_mismatch(rows: int) -> pa.Table:
    column = pa.array([None] * rows, pa.timestamp("us", "UTC"))
    if rows:
        column = pa.array([1_000_000] * rows, pa.int64()).cast(pa.timestamp("us", "UTC"))
    meta = {"timezone": "America/New_York"}
    return _with_pandas(pa.table({"c": column}), _entry("c", "datetimetz", "datetime64[ns]", meta))


KINDS = {
    "dictionary": (_dictionary, "dictionary"),
    "pandas_metadata": (_zone_mismatch, "pandas_metadata"),
    "date64_time_of_day": (lambda rows: _date64([1] * rows), "date64_time_of_day"),
}


@pytest.mark.parametrize("rows", [0, 4])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_each_kind_gives_the_same_verdict_empty_or_populated(kind: str, rows: int) -> None:
    build, expected = KINDS[kind]
    table = build(rows)
    if kind == "date64_time_of_day" and rows == 0:
        assert check_source_dates(table, table="t", date_read={"c"}) is table
        return
    exc = _refusal(table, {"c"})
    assert (exc.table, exc.column, exc.kind) == ("t", "c", expected)
    assert str(exc) == _text(kind)


def test_an_all_null_date64_has_no_time_of_day() -> None:
    table = _date64([None, None])
    assert check_source_dates(table, table="t", date_read={"c"}) is table


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_column_no_strategy_reads_is_admitted_as_the_same_object(kind: str) -> None:
    table = KINDS[kind][0](3)
    assert check_source_dates(table, table="t", date_read=set()) is table
    assert check_source_dates(table, table="t", date_read={"other"}) is table


def test_a_record_batch_is_judged_like_a_table() -> None:
    batch = _date64([_DAY_MS, 1]).to_batches()[0]
    assert _refusal(batch, {"c"}).kind == "date64_time_of_day"
    ok = _date64([_DAY_MS, -_DAY_MS]).to_batches()[0]
    assert check_source_dates(ok, table="t", date_read={"c"}) is ok


@pytest.mark.parametrize("ticks", [-1, 1, _DAY_MS + 1, -_DAY_MS - 1])
def test_a_date64_time_of_day_is_refused_on_either_side_of_zero(ticks: int) -> None:
    assert _refusal(_date64([_DAY_MS, ticks]), {"c"}).kind == "date64_time_of_day"


def test_a_date64_of_whole_days_is_admitted_even_far_from_the_epoch() -> None:
    table = _date64([0, -62_135_596_800_000, 253_402_214_400_000])
    assert check_source_dates(table, table="t", date_read={"c"}) is table


def test_a_date64_scan_covers_rows_past_the_first_window() -> None:
    table = _date64([_DAY_MS] * 70_000 + [5])
    assert _refusal(table, {"c"}).kind == "date64_time_of_day"


def test_a_string_with_an_extension_descriptor_is_refused_without_naming_it() -> None:
    table = _with_pandas(pa.table({"c": pa.array(["2020-01-01"])}), _entry("c", "integer", "Int64"))
    exc = _refusal(table, {"c"})
    assert str(exc) == _text("pandas_metadata")
    assert "Int64" not in str(exc) + repr(exc)


def test_the_zone_in_the_metadata_never_reaches_the_text() -> None:
    exc = _refusal(_zone_mismatch(2), {"c"})
    shown = str(exc) + repr(exc) + repr(exc.args)
    assert "America" not in shown
    assert "datetime64" not in shown


def test_a_blob_that_cannot_be_read_refuses_a_date_read_with_no_column() -> None:
    table = pa.table(
        {"c": pa.array([18262], pa.int32()).cast(pa.date32())}
    ).replace_schema_metadata({b"pandas": b'{"columns": ['})
    exc = _refusal(table, {"c"})
    assert (exc.column, exc.kind) == (None, "pandas_metadata")
    assert str(exc) == _text("pandas_metadata", "A column of table 't'")
    assert check_source_dates(table, table="t", date_read=set()) is table


def test_a_dictionary_of_text_is_not_a_date_dictionary() -> None:
    table = pa.table({"c": pa.array(["2020-01-01"]).dictionary_encode()})
    assert check_source_dates(table, table="t", date_read={"c"}) is table


# AT-V3, function part: a container that holds a date is refused by type, read or not.
_DATE = pa.date32()
CONTAINERS = {
    "list": pa.array([[18262]], pa.list_(pa.int32())).cast(pa.list_(_DATE)),
    "large_list": pa.array([[1]], pa.large_list(pa.timestamp("us"))),
    "fixed_size_list": pa.array([[18262]], pa.list_(pa.int32(), 1)).cast(pa.list_(_DATE, 1)),
    "struct": pa.array([{"d": 18262}], pa.struct([("d", pa.int32())])).cast(
        pa.struct([("d", _DATE)])
    ),
    "map": pa.array([[("k", 18262)]], pa.map_(pa.string(), pa.int32())).cast(
        pa.map_(pa.string(), _DATE)
    ),
    "dictionary": pa.DictionaryArray.from_arrays(
        pa.array([0], pa.int8()),
        pa.array([{"d": 18262}], pa.struct([("d", pa.int32())])).cast(pa.struct([("d", _DATE)])),
    ),
}


@pytest.mark.parametrize("read", [set(), {"c"}])
@pytest.mark.parametrize("kind", sorted(CONTAINERS))
def test_a_container_of_dates_is_refused_by_type(kind: str, read: set[str]) -> None:
    exc = _refusal(pa.table({"c": CONTAINERS[kind]}), read)
    assert (exc.table, exc.column, exc.kind) == ("t", "c", kind)
    assert f"Type kind {kind}." in str(exc)


def test_the_type_gate_judges_a_zero_row_table() -> None:
    empty = pa.table({"c": pa.array([], pa.list_(_DATE))})
    assert _refusal(empty, set()).kind == "list"


@pytest.mark.parametrize(
    "column",
    [
        pa.array([[1]], pa.list_(pa.int64())),
        pa.array([[1]], pa.list_(pa.time64("ns"))),
        pa.array([{"d": 1}], pa.struct([("d", pa.duration("s"))])),
    ],
)
def test_a_container_with_no_date_leaf_passes_the_gate(column: pa.Array) -> None:
    table = pa.table({"c": column})
    assert check_source_dates(table, table="t", date_read=set()) is table


def test_the_unrepresentable_error_names_the_place_and_keeps_the_count_off_the_text() -> None:
    exc = SourceDateUnrepresentableError(table="t", column="c", count=7)
    assert exc.count == 7
    assert str(exc) == (
        f"[{reasons.runtime.SOURCE_DATE_UNREPRESENTABLE}] "
        f"{reasons.get('runtime', reasons.runtime.SOURCE_DATE_UNREPRESENTABLE).summary} "
        "table 't' column 'c'."
    )
    assert "7" not in str(exc)


def test_both_reasons_are_registered() -> None:
    # No `since` check: a release stamps every "unreleased" reason, so pinning it breaks main.
    for code in (
        reasons.runtime.SOURCE_DATE_UNREPRESENTABLE,
        reasons.runtime.SOURCE_DATE_TYPE_UNSUPPORTED,
    ):
        assert reasons.get("runtime", code).code == code
