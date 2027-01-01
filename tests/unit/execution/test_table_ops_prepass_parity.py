"""The prepass of table transforms in chunks against today's whole-table transforms.

The prepass reads the source in batches, keeps only what the ops need, and returns the kept source
positions and the derived columns. Every case here must give what `apply_table_transforms` gives on
the whole table: the same rows, values, types and order, or the same refusal. The oracle is today's
code, never the code under test.

`test_the_case_means_what_it_says` needs only the oracle, so a case that stops testing its subject
fails on its own.
"""

from __future__ import annotations

import inspect
import json
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import apply_table_transforms
from decoy_engine._pandas_meta._columns import stored_index_fields
from decoy_engine.config import SOURCE_ORIGIN, final_bindings, parse_ops
from decoy_engine.errors import DecoyError
from decoy_engine.execution import _transforms_table
from decoy_engine.execution.chunked._table_ops_prepass import prepass_table_ops

_BIG = 2**60
_INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "bit_width": 64, "signed": True},
}


def _filter(expression: str) -> dict[str, Any]:
    return {"op": "filter", "expression": expression}


def _derive(column: str, expression: str) -> dict[str, Any]:
    return {"op": "derive", "column": column, "expression": expression}


def _drop(*columns: str) -> dict[str, Any]:
    return {"op": "drop_column", "columns": list(columns)}


def _limit(n: int) -> dict[str, Any]:
    return {"op": "limit", "n": n}


def _dedupe(*columns: str) -> dict[str, Any]:
    return {"op": "dedupe", "columns": list(columns)}


def _declared(*names: str, **extra: Any) -> list[dict[str, Any]]:
    return [{"name": n, "strategy": "passthrough", **_INTEGER, **extra} for n in names]


def _config(ops: list[dict[str, Any]], columns: list[dict[str, Any]] | None = None) -> dict:
    entry = columns or [{"name": "k", "strategy": "passthrough"}]
    return {"tables": [{"name": "t", "columns": entry, "transforms": ops}]}


def _people() -> pa.Table:
    return pa.table(
        {
            "k": pa.array(range(8)),
            "age": pa.array([10, 30, None, 18, 17, 99, None, 40]),
            "first": pa.array(["a", "b", "a", None, "c", "a", "d", "b"]),
            "last": pa.array(["x", "y", "x", "z", None, "x", "w", "y"]),
            "u": pa.array([2**64 - 1, 0, 5, 6, 7, 8, 9, 1], pa.uint64()),
            "w": pa.array([_BIG + 1, None, 3, _BIG + 3, 4, 5, 6, 7]),
            "a": pa.array(["1", "2", "3", "4", "5", "6", "7", "bad"]),
            "b": pa.array(["bad", "2", "1", "1", "1", "1", "1", "1"]),
            "__row": pa.array([7, 6, 5, 4, 3, 2, 1, 0]),
            "copy": pa.array(["c"] * 8),
        }
    )


def _indexed() -> pa.Table:
    frame = _people().select(["age", "first"]).to_pandas().set_index("first")
    return pa.Table.from_pandas(frame)


# name: (ops, config columns, table, the oracle's refusal code or None)
_CASES: dict[str, tuple[list, list | None, Any, str | None]] = {
    "filter": ([_filter("age >= 18")], None, _people, None),
    "whole_column_mean": ([_filter("age > age.mean()")], None, _people, None),
    "whole_column_cumsum": ([_derive("c", "k.cumsum()")], None, _people, None),
    "whole_column_rank": ([_filter("age.rank() > 2")], None, _people, None),
    "shift_on_text": ([_derive("s", "first.shift(1)")], None, _people, "derive_expression_error"),
    "overflow_across_batches": ([_filter("u - 1 > 5")], None, _people, "filter_expression_error"),
    "join_two_texts": ([_derive("full", "first + ' ' + last")], None, _people, None),
    "derive_then_filter": ([_derive("z", "age * 2"), _filter("z > 36")], None, _people, None),
    "large_integers": ([_derive("w2", "w * 2"), _filter("w > 3")], None, _people, None),
    "division_by_zero": (
        [_derive("q", "age // (k - k)")],
        None,
        _people,
        "derive_expression_error",
    ),
    "null_test": ([_filter("first.isnull()")], None, _people, None),
    "limit_before_filter": ([_limit(5), _filter("age >= 18")], None, _people, None),
    "limit_after_filter": ([_filter("age >= 18"), _limit(2)], None, _people, None),
    "limit_zero": ([_limit(0), _derive("z", "age + 1")], None, _people, None),
    "dedupe_named": ([_dedupe("first", "last")], None, _people, None),
    "dedupe_then_filter": ([_dedupe("first"), _filter("age > 0")], None, _people, None),
    "drop_unread": ([_drop("u", "w"), _filter("age > 20")], None, _people, None),
    "drop_then_derive_same_name": ([_drop("u"), _derive("u", "age + 1")], None, _people, None),
    "derive_existing": ([_derive("u", "age + 1")], None, _people, "derive_column_already_exists"),
    "derive_onto_a_source_column_no_op_reads": (
        [_derive("copy", "k")],
        None,
        _people,
        "derive_column_already_exists",
    ),
    "drop_then_derive_a_source_name": (
        [_drop("copy"), _derive("copy", "k")],
        None,
        _people,
        None,
    ),
    "limit_only": ([_limit(3)], None, _people, None),
    "drop_only": ([_drop("first", "a")], None, _people, None),
    "derived_from_a_masked_column": (
        [_derive("plain", "first")],
        [{"name": "first", "strategy": "redact"}],
        _people,
        "derived_column_needs_entry",
    ),
    "derive_under_the_stored_index_name": (
        [_derive("first", "age")],
        None,
        _indexed,
        None,
    ),
    "drop_of_the_stored_index": (
        [_drop("first")],
        None,
        _indexed,
        "config_references_stored_index",
    ),
    "drop_missing": ([_drop("nope")], None, _people, "drop_column_missing"),
    "filter_missing": ([_filter("nope > 1")], None, _people, "filter_expression_error"),
    "filter_dropped": (
        [_drop("age"), _filter("age > 1")],
        None,
        _people,
        "filter_expression_error",
    ),
    "not_boolean": ([_filter("age + 1")], None, _people, "filter_expression_not_boolean"),
    "no_column_read": ([_filter("1 > 0")], None, _people, "filter_expression_not_boolean"),
    "all_rows_removed": ([_filter("age > 1000")], None, _people, None),
    "index_name": ([_filter("index > 3")], None, _people, None),
    "first_failing_op_is_data": (
        [_filter("u - 1 > 5"), _drop("nope")],
        None,
        _people,
        "filter_expression_error",
    ),
    "first_failing_op_is_schema": (
        [_drop("nope"), _filter("u - 1 > 5")],
        None,
        _people,
        "drop_column_missing",
    ),
    "backticks_and_list": ([_filter("`age` > 20 and first in ['a', 'b']")], None, _people, None),
    "source_named_row": (
        [_derive("again", "__row + 0"), _filter("__row > 2")],
        None,
        _people,
        None,
    ),
    "typed_fail": ([_filter("a > b")], _declared("a", "b"), _people, "declared_integer_invalid"),
    "typed_fail_read_order": (
        [_filter("b > a")],
        _declared("a", "b"),
        _people,
        "declared_integer_invalid",
    ),
    "typed_null": ([_filter("a > b")], _declared("a", "b", error_policy="null"), _people, None),
    "typed_after_limit": ([_limit(3), _filter("a > 0")], _declared("a", "b"), _people, None),
}


def _prepass(config: dict, table: pa.Table, batch_rows: int) -> Any:
    """The one seam of part one: batches in, kept positions and derived columns out."""
    batches = (pa.Table.from_batches([b]) for b in table.to_batches(max_chunksize=batch_rows))
    return prepass_table_ops(config, "t", table.schema, batches, date_read=None)


def _whole_table_rows(config: dict, table: pa.Table) -> int:
    try:
        return apply_table_transforms(config, "t", table).num_rows
    except DecoyError as exc:  # never let the oracle's refusal stand for the prepass's
        raise AssertionError("the prepass accepted what the whole table refuses") from exc


def _rebuilt(config: dict, table: pa.Table, batch_rows: int) -> pa.Table:
    """What the stream will splice: source columns by position, derived columns by result row."""
    found = _prepass(config, table, batch_rows)
    assert found.declined is None, found.declined
    assert len(found.positions) == _whole_table_rows(config, table)
    source = table.drop_columns(sorted(stored_index_fields(table.schema)))
    ops = parse_ops(config["tables"][0]["transforms"])
    names, fields, arrays = [], [], []
    for name, origin in final_bindings(source.column_names, ops):
        if origin == SOURCE_ORIGIN:
            fields.append(source.schema.field(name))
            arrays.append(source.column(name).take(found.positions))
        else:
            arrays.append(found.derived.column(name))
            fields.append(pa.field(name, arrays[-1].type))
        names.append(name)
    return pa.Table.from_arrays(arrays, schema=pa.schema(fields))


def _stored(column: pa.ChunkedArray) -> pa.ChunkedArray:
    """Dates and timestamps as their stored numbers: an extreme one has no Python value."""
    if pa.types.is_date32(column.type):
        return column.cast(pa.int32())
    if pa.types.is_date64(column.type) or pa.types.is_timestamp(column.type):
        return column.cast(pa.int64())
    return column


def _outcome(build: Any) -> tuple[Any, ...]:
    try:
        table = build()
    except DecoyError as exc:  # the refusal is the value under test; anything else is a fault
        counts = getattr(exc, "counts", None)
        return ("refused", type(exc).__name__, str(getattr(exc, "code", "")), str(exc), str(counts))
    columns = [(f.name, str(f.type), f.metadata) for f in table.schema]
    return ("rows", columns, [repr(_stored(column).to_pylist()) for column in table.columns])


def _oracle(config: dict, table: pa.Table) -> tuple[Any, ...]:
    return _outcome(lambda: apply_table_transforms(config, "t", table))


@pytest.mark.parametrize("name", _CASES)
def test_the_case_means_what_it_says(name: str) -> None:
    ops, columns, table, code = _CASES[name]
    outcome = _oracle(_config(ops, columns), table())
    if code is None:
        assert outcome[0] == "rows", outcome
    else:
        assert (outcome[0], outcome[2]) == ("refused", code), outcome


@pytest.mark.parametrize("batch_rows", [1, 3, 1000])
@pytest.mark.parametrize("name", _CASES)
def test_the_prepass_gives_what_the_whole_table_gives(name: str, batch_rows: int) -> None:
    ops, columns, table, _ = _CASES[name]
    config = _config(ops, columns)
    whole = table()

    got = _outcome(lambda: _rebuilt(config, whole, batch_rows))

    assert got == _oracle(config, whole)


@pytest.mark.parametrize(
    "ops",
    [
        [{"op": "sort", "by": ["age"]}],
        [{"op": "dedupe"}],
        [_filter("age.apply(lambda v: v > 1)")],
    ],
    ids=["sort", "dedupe_all", "unreadable_expression"],
)
def test_the_prepass_declines_what_needs_the_whole_table(ops: list[dict[str, Any]]) -> None:
    assert _prepass(_config(ops), _people(), 3).declined is not None


# ── columns that no op reads ──────────────────────────────────────────────────

_I64 = 2**63 - 1

# Proven to convert for every value, so such a column is left out of the prepass.
_LEFT_OUT: dict[str, tuple[pa.DataType, list[Any]]] = {
    "string": (pa.string(), ["a", "", None]),
    "large_string": (pa.large_string(), ["a", None, "b"]),
    "bool": (pa.bool_(), [True, False, None]),
    "int8": (pa.int8(), [-128, 127, None]),
    "int16": (pa.int16(), [-32768, 32767, None]),
    "int32": (pa.int32(), [-(2**31), 2**31 - 1, None]),
    "int64": (pa.int64(), [-_I64 - 1, _I64, None]),
    "uint8": (pa.uint8(), [0, 255, None]),
    "uint16": (pa.uint16(), [0, 65535, None]),
    "uint32": (pa.uint32(), [0, 2**32 - 1, None]),
    "uint64": (pa.uint64(), [0, 2**64 - 1, None]),
    "float32": (pa.float32(), [float("inf"), float("nan"), None]),
    "float64": (pa.float64(), [float("-inf"), 1.7e308, None]),
    **{
        f"timestamp_{unit}{'_tz' if zone else ''}": (
            pa.timestamp(unit, tz=zone),
            [-_I64, _I64, None],
        )
        for unit in ("s", "ms", "us", "ns")
        for zone in (None, "Europe/Oslo")
    },
}

# Converted batch by batch in the prepass and thrown away, so a late bad value still refuses.
_CHECKED: dict[str, tuple[pa.DataType, Any]] = {
    "date32": (pa.date32(), 2**31 - 1),
    "date64": (pa.date64(), 86_400_000 * 3_000_000),
}

# Not on the list: the job keeps today's path.
_DECLINED: dict[str, pa.Array] = {
    "time32": pa.array([1, None], pa.time32("s")),
    "time64_us": pa.array([1, None], pa.time64("us")),
    "time64_ns": pa.array([1000, None], pa.time64("ns")),
    "decimal128": pa.array([None, None], pa.decimal128(38, 0)),
    "duration": pa.array([1, None], pa.duration("ns")),
    "binary": pa.array([b"x", None], pa.binary()),
    "float16": pa.array([None, None], pa.float16()),
    "null": pa.array([None, None], pa.null()),
    "dictionary": pa.array(["x", None]).dictionary_encode(),
    "list": pa.array([[1], None], pa.list_(pa.int64())),
    "struct": pa.array([{"a": 1}, None], pa.struct([("a", pa.int64())])),
}


def _with_column(values: pa.Array) -> pa.Table:
    return pa.table({"k": pa.array(range(len(values))), "x": values})


def _of(kind: pa.DataType, cells: list[Any]) -> pa.Array:
    if pa.types.is_date(kind):  # from the stored number, so that a value past year 9999 builds
        width = pa.int32() if pa.types.is_date32(kind) else pa.int64()
        return pa.array(cells, width).cast(kind)
    return pa.array(cells, kind)


@pytest.mark.parametrize("ops", [[_filter("k >= 0")], [_drop("x")]], ids=["unread", "dropped"])
@pytest.mark.parametrize("name", _LEFT_OUT)
def test_a_listed_type_is_left_out_and_changes_nothing(name: str, ops: list) -> None:
    kind, cells = _LEFT_OUT[name]
    config, whole = _config(ops), _with_column(_of(kind, cells))

    assert _oracle(config, whole)[0] == "rows"
    assert _outcome(lambda: _rebuilt(config, whole, 1)) == _oracle(config, whole)


@pytest.mark.parametrize("ops", [[_filter("k >= 0")], [_drop("x")]], ids=["unread", "dropped"])
@pytest.mark.parametrize("name", _CHECKED)
def test_a_late_date_out_of_range_refuses_as_before(name: str, ops: list) -> None:
    kind, bad = _CHECKED[name]
    config, whole = _config(ops), _with_column(_of(kind, [0, None, 0, bad]))

    expected = _oracle(config, whole)
    assert expected[0] == "refused", expected
    assert _outcome(lambda: _rebuilt(config, whole, 1)) == expected


@pytest.mark.parametrize("name", _CHECKED)
def test_a_date_column_in_range_stays_on_the_lane(name: str) -> None:
    kind, _ = _CHECKED[name]
    config, whole = _config([_drop("x")]), _with_column(_of(kind, [0, None, 0]))

    assert _outcome(lambda: _rebuilt(config, whole, 1)) == _oracle(config, whole)


# Which of several bad columns is named may differ from the whole table. That the job is refused
# may not: every value that is refused today is refused.


@pytest.mark.parametrize("at", [0, 1, 3], ids=["first_batch", "middle_batch", "last_batch"])
@pytest.mark.parametrize("read", [False, True], ids=["unread", "read"])
@pytest.mark.parametrize("name", _CHECKED)
def test_every_date_value_refused_today_is_refused(name: str, read: bool, at: int) -> None:
    kind, bad = _CHECKED[name]
    cells = [0, 0, 0, 0]
    cells[at] = bad
    whole = pa.table({"k": pa.array(range(4)), "x": _of(kind, cells)})
    config = _config([_filter("x == x" if read else "k >= 0")])

    assert _oracle(config, whole)[0] == "refused"
    assert _outcome(lambda: _rebuilt(config, whole, 1))[0] == "refused"


@pytest.mark.parametrize("name", _CHECKED)
def test_an_unread_date_column_in_range_stays_on_the_lane(name: str) -> None:
    kind, _ = _CHECKED[name]
    config, whole = _config([_filter("k >= 1")]), _with_column(_of(kind, [0, None, 0]))

    assert _outcome(lambda: _rebuilt(config, whole, 1)) == _oracle(config, whole)


@pytest.mark.parametrize("name", _DECLINED)
def test_an_unlisted_type_that_no_op_names_keeps_todays_path(name: str) -> None:
    whole = _with_column(_DECLINED[name])

    assert _prepass(_config([_filter("k >= 0")]), whole, 1).declined == "unread_column_type"


@pytest.mark.parametrize("name", _DECLINED)
def test_a_dropped_column_is_read_as_it_is(name: str) -> None:
    config, whole = _config([_drop("x")]), _with_column(_DECLINED[name])

    assert _outcome(lambda: _rebuilt(config, whole, 1)) == _oracle(config, whole)


def test_a_dropped_time_column_with_one_late_nanosecond_still_refuses() -> None:
    whole = _with_column(pa.array([0, 0, 1], pa.time64("ns")))
    config = _config([_drop("x")])

    expected = _oracle(config, whole)
    assert expected[0] == "refused", expected
    assert _outcome(lambda: _rebuilt(config, whole, 1)) == expected


def test_a_declined_job_reads_nothing() -> None:
    def batches() -> Any:
        raise AssertionError("the source was read")
        yield

    found = prepass_table_ops(
        _config([{"op": "sort", "by": ["age"]}]),
        "t",
        _people().schema,
        batches(),
        date_read=None,
    )

    assert (found.declined, found.positions, found.derived) == ("sort", None, None)


def test_a_date_a_strategy_reads_is_judged_on_every_batch() -> None:
    day = 86_400_000
    whole = pa.table({"k": pa.array(range(3)), "x": _of(pa.date64(), [0, day, day + 1])})

    with pytest.raises(DecoyError) as info:
        prepass_table_ops(
            _config([_filter("k >= 0")]),
            "t",
            whole.schema,
            (pa.Table.from_batches([b]) for b in whole.to_batches(max_chunksize=1)),
            date_read={"x"},
        )

    assert info.value.code == "source_date_type_unsupported"


def test_repeated_source_names_still_refuse() -> None:
    whole = pa.Table.from_arrays([pa.array([1]), pa.array([2])], names=["k", "k"])
    config = _config([_limit(1)])

    expected = _oracle(config, whole)
    assert expected[2] == "duplicate_source_field_names", expected
    assert _outcome(lambda: _rebuilt(config, whole, 1)) == expected


def test_the_returned_columns_are_the_surviving_derives_in_order() -> None:
    config = _config(
        [
            _derive("z", "age * 2"),
            _derive("gone", "z + 1"),
            _filter("z > 36"),
            _derive("full", "first + ' ' + last"),
            _drop("gone"),
        ]
    )

    found = _prepass(config, _people(), 3)

    assert found.derived.schema.names == ["z", "full"]
    assert [str(t) for t in found.derived.schema.types] == ["int64", "string"]
    assert found.derived.column("z").to_pylist() == [60, 198, 80]
    assert found.derived.column("full").to_pylist() == ["b y", "a x", "b y"]
    assert found.positions.to_pylist() == [1, 5, 7]


def test_only_the_named_columns_reach_the_ops(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    real = _transforms_table._apply_ops

    def spy(table: pa.Table, *args: Any, **kwargs: Any) -> pa.Table:
        seen.append(table.column_names)
        return real(table, *args, **kwargs)

    monkeypatch.setattr(_transforms_table, "_apply_ops", spy)

    _prepass(_config([_filter("age > 1"), _drop("w")]), _people(), 3)

    assert seen == [["age", "w"]]


def _footed(table: pa.Table, columns: list[dict[str, Any]], index: list[Any]) -> pa.Table:
    blob = {"columns": columns, "index_columns": index, "column_indexes": []}
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


def _entry(name: str, pandas_type: str, numpy_type: str | None) -> dict[str, Any]:
    entry = {"name": name, "field_name": name, "pandas_type": pandas_type, "metadata": None}
    return entry if numpy_type is None else {**entry, "numpy_type": numpy_type}


def test_a_footer_that_narrows_a_column_no_op_names_keeps_todays_path() -> None:
    whole = _footed(
        pa.table({"k": pa.array([1]), "x": pa.array([128])}),
        [_entry("k", "int64", "int64"), _entry("x", "int8", "Int8")],
        [],
    )
    config = _config([_filter("k >= 0")])

    assert _oracle(config, whole)[0] == "refused"
    assert _prepass(config, whole, 1).declined == "unread_column_footer"


def test_an_unusable_footer_over_a_stored_index_keeps_todays_path() -> None:
    whole = _footed(
        pa.table({"k": pa.array([10, 20]), "junk": pa.array([1, 2])}),
        [_entry("k", "int64", "int64"), _entry("junk", "int64", None)],
        ["k"],
    )
    config = _config([_filter("k > 15")])

    # Read whole, the footer is dropped and `k` is a data column.
    assert _oracle(config, whole)[0] == "rows"
    assert _prepass(config, whole, 1).declined == "unread_column_footer"


def test_a_footer_that_says_what_the_columns_are_stays_on_the_lane() -> None:
    whole = pa.Table.from_pandas(_people().select(["k", "first"]).to_pandas())
    assert b"pandas" in whole.schema.metadata
    config = _config([_filter("k > 2")])

    assert _outcome(lambda: _rebuilt(config, whole, 3)) == _oracle(config, whole)


@pytest.mark.parametrize("ops", [[_drop("x")], [_limit(1), _drop("x")]], ids=["drop", "limit"])
def test_dropping_the_last_column_keeps_todays_path(ops: list[dict[str, Any]]) -> None:
    whole = pa.table({"x": pa.array([1, 2])})

    assert apply_table_transforms(_config(ops), "t", whole).num_rows == 0
    assert _prepass(_config(ops), whole, 1).declined == "no_columns_left"


def test_the_date_judgement_has_to_be_chosen() -> None:
    parameter = inspect.signature(prepass_table_ops).parameters["date_read"]

    assert (parameter.kind, parameter.default) == (parameter.KEYWORD_ONLY, parameter.empty)


def test_a_zone_no_one_knows_refuses_without_a_row() -> None:
    schema = pa.schema([("k", pa.int64()), ("x", pa.timestamp("us", tz="No/Such_Zone"))])

    with pytest.raises(DecoyError) as info:
        prepass_table_ops(_config([_limit(1)]), "t", schema, iter(()), date_read=set())

    assert info.value.code == "source_date_unrepresentable"
