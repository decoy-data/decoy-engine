"""NO-INFER-DATES: parent_window_respected binds each date field from its own Arrow type.

Parent start, parent end and child each bind alone, before any cell is read. A native date or
timestamp needs no declaration. Text needs its strptime layout and a number needs its unit, both
declared in `params`. An undeclared text or numeric field is refused with a fixed, value-free
message, never guessed from the first cell.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.errors import ValidatorStateError
from decoy_engine.validators import validate

MARK = "CELL-CANARY-7731"
ROLES = ("start", "end", "child")
FORMAT_KEY = {"start": "window_start_format", "end": "window_end_format", "child": "child_format"}
UNIT_KEY = {"start": "window_start_unit", "end": "window_end_unit", "child": "child_unit"}


def _config(declared: dict[str, Any] | None = None) -> dict[str, Any]:
    params = {
        "child_table": "child",
        "child_column": "d",
        "parent_table": "parent",
        "window_start_column": "start",
        "window_end_column": "end",
        **(declared or {}),
    }
    return {
        "validators": [{"name": "parent_window_respected", "params": params}],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["pid"]}],
            }
        ],
    }


def _outputs(start: pa.Array, end: pa.Array, child: pa.Array) -> dict[str, pa.Table]:
    return {
        "parent": pa.table({"id": [1], "start": start, "end": end}),
        "child": pa.table({"pid": [1] * len(child), "d": child}),
    }


def _failing(
    outputs: dict[str, pa.Table], declared: dict[str, Any] | None = None
) -> tuple[int, ...]:
    report = validate(outputs, _config(declared))
    return tuple(i for f in report.findings for i in f.failing_row_indices)


def _refusal_code() -> str:
    return reasons.runtime.VALIDATOR_DATE_BINDING_UNDECLARED


# --- the plan's red case: integer bounds must not read as timestamps -------------------------


def test_integer_bounds_and_child_are_refused_not_compared() -> None:
    outputs = _outputs(pa.array([1000]), pa.array([3000]), pa.array([2000]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config())
    assert exc.value.code == _refusal_code()


@pytest.mark.parametrize("role", ROLES)
def test_one_undeclared_numeric_role_is_refused(role: str) -> None:
    start, end, child = pa.array([1000]), pa.array([3000]), pa.array([2000])
    declared = {UNIT_KEY[r]: "s" for r in ROLES if r != role}
    with pytest.raises(ValidatorStateError) as exc:
        validate(_outputs(start, end, child), _config(declared))
    assert exc.value.code == _refusal_code()
    assert UNIT_KEY[role] in str(exc.value)


@pytest.mark.parametrize("role", ROLES)
def test_one_undeclared_text_role_is_refused(role: str) -> None:
    start, end = pa.array(["2020-01-01"]), pa.array(["2020-12-31"])
    child = pa.array(["2020-06-01"])
    declared = {FORMAT_KEY[r]: "%Y-%m-%d" for r in ROLES if r != role}
    with pytest.raises(ValidatorStateError) as exc:
        validate(_outputs(start, end, child), _config(declared))
    assert exc.value.code == _refusal_code()
    assert FORMAT_KEY[role] in str(exc.value)


def test_refusal_is_value_free() -> None:
    outputs = _outputs(pa.array([MARK]), pa.array(["2020-12-31"]), pa.array(["2020-06-01"]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config())
    assert MARK not in str(exc.value)
    assert MARK not in repr(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_a_type_that_is_no_date_is_refused() -> None:
    outputs = _outputs(pa.array([True]), pa.array([True]), pa.array([True]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config())
    assert exc.value.code == _refusal_code()


# --- explicit units -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "scale"), [("s", 1), ("ms", 1_000), ("us", 1_000_000), ("ns", 1_000_000_000)]
)
def test_integer_columns_with_a_declared_unit_give_the_interval_verdict(
    unit: str, scale: int
) -> None:
    start, end = 1_600_000_000 * scale, 1_700_000_000 * scale
    child = [
        1_650_000_000 * scale,
        1_800_000_000 * scale,
        1_500_000_000 * scale,
        1_600_000_000 * scale,
    ]
    declared = {UNIT_KEY[r]: unit for r in ROLES}
    outputs = _outputs(pa.array([start]), pa.array([end]), pa.array(child))
    assert _failing(outputs, declared) == (1, 2)


def test_the_unit_decides_the_verdict_not_a_guess() -> None:
    # The same integers are in range read as seconds and out of range read as milliseconds.
    outputs = _outputs(pa.array([1000]), pa.array([3000]), pa.array([2000]))
    assert _failing(outputs, {UNIT_KEY[r]: "s" for r in ROLES}) == ()
    mixed = {"window_start_unit": "s", "window_end_unit": "s", "child_unit": "ms"}
    assert _failing(outputs, mixed) == (0,)


def test_day_unit_and_a_float_column() -> None:
    outputs = _outputs(pa.array([18000.0]), pa.array([19000.0]), pa.array([18500.0, 19500.0, None]))
    assert _failing(outputs, {UNIT_KEY[r]: "day" for r in ROLES}) == (1,)


def test_an_unknown_unit_is_refused_at_construction() -> None:
    outputs = _outputs(pa.array([1]), pa.array([2]), pa.array([1]))
    with pytest.raises(ValueError, match="parent_window_respected"):
        validate(outputs, _config({"child_unit": "fortnight"}))


# --- native dates and timestamps need nothing ------------------------------------------------


def test_native_dates_need_no_layout() -> None:
    d = dt.date
    outputs = _outputs(
        pa.array([d(2020, 1, 1)]),
        pa.array([d(2020, 12, 31)]),
        pa.array([d(2020, 6, 1), d(2021, 1, 1), d(2020, 12, 31), None]),
    )
    assert _failing(outputs) == (1,)


def test_native_timestamps_need_no_layout_and_roles_may_differ() -> None:
    t = dt.datetime
    outputs = _outputs(
        pa.array([dt.date(2020, 1, 1)], pa.date32()),
        pa.array([t(2020, 12, 31, 23, 59, 59)], pa.timestamp("ms")),
        pa.array(
            [t(2020, 6, 1, tzinfo=dt.timezone.utc), t(2021, 1, 1, tzinfo=dt.timezone.utc)],
            pa.timestamp("ns", tz="UTC"),
        ),
    )
    assert _failing(outputs) == (1,)


def test_a_native_child_ignores_a_declared_layout() -> None:
    outputs = _outputs(
        pa.array([dt.date(2020, 1, 1)]),
        pa.array([dt.date(2020, 12, 31)]),
        pa.array([dt.date(2020, 6, 1)]),
    )
    assert _failing(outputs, {"child_format": "%d/%m/%Y"}) == ()


# --- text with a declared layout, one layout per role --------------------------------------


def test_text_roles_each_use_their_own_layout() -> None:
    outputs = _outputs(
        pa.array(["01/01/2020"]),  # day first
        pa.array(["2020-12-31"]),  # ISO
        pa.array(["06/15/2020", "01/05/2021", "12/31/2020"]),  # month first
    )
    declared = {
        "window_start_format": "%d/%m/%Y",
        "window_end_format": "%Y-%m-%d",
        "child_format": "%m/%d/%Y",
    }
    assert _failing(outputs, declared) == (1,)


def test_the_layout_decides_the_verdict_not_the_first_cell() -> None:
    outputs = _outputs(pa.array(["2020-01-01"]), pa.array(["2020-12-31"]), pa.array(["2020-03-05"]))
    iso = {FORMAT_KEY[r]: "%Y-%m-%d" for r in ROLES}
    assert _failing(outputs, iso) == ()
    # Read as year-day-month, "2020-01-13" has month 13 and is no date.
    wrong = {**iso, "child_format": "%Y-%d-%m"}
    inside = _outputs(pa.array(["2020-01-01"]), pa.array(["2020-12-31"]), pa.array(["2020-01-13"]))
    assert _failing(inside, wrong) == (0,)


def test_a_cell_that_misses_the_declared_layout_is_a_finding_and_a_null_is_skipped() -> None:
    outputs = _outputs(
        pa.array(["2020-01-01"]),
        pa.array(["2020-12-31"]),
        pa.array(["2020-06-01", "03/05/2020", "garbage", None, ""]),
    )
    declared = {FORMAT_KEY[r]: "%Y-%m-%d" for r in ROLES}
    assert _failing(outputs, declared) == (1, 2, 4)


def test_chunking_does_not_change_the_verdict() -> None:
    child = pa.chunked_array([pa.array(["2021-01-01"]), pa.array(["2020-06-01", "2019-01-01"])])
    outputs = {
        "parent": pa.table({"id": [1], "start": ["2020-01-01"], "end": ["2020-12-31"]}),
        "child": pa.table({"pid": [1, 1, 1], "d": child}),
    }
    declared = {FORMAT_KEY[r]: "%Y-%m-%d" for r in ROLES}
    assert _failing(outputs, declared) == (0, 2)


def test_an_all_null_untyped_child_needs_no_declaration() -> None:
    outputs = _outputs(
        pa.array([dt.date(2020, 1, 1)]), pa.array([dt.date(2020, 12, 31)]), pa.array([None])
    )
    assert _failing(outputs) == ()


# --- refusal text renders names through the one name renderer --------------------------------

_URL_NAME = "https://svc-user:CANARY-PW-5521@db.example/x"


def test_an_ordinary_table_and_column_name_appear_in_the_refusal() -> None:
    outputs = _outputs(pa.array([1000]), pa.array([3000]), pa.array([2000]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config())
    assert "column start of table parent" in str(exc.value)


@pytest.mark.parametrize("where", ["column", "table"])
def test_a_credential_url_used_as_a_name_is_not_shown(where: str) -> None:
    config = _config()
    outputs = _outputs(pa.array([1000]), pa.array([3000]), pa.array([2000]))
    if where == "column":
        outputs["child"] = outputs["child"].rename_columns(["pid", _URL_NAME])
        config["validators"][0]["params"]["child_column"] = _URL_NAME
        declared = {UNIT_KEY["start"]: "s", UNIT_KEY["end"]: "s"}
    else:
        outputs["parent"], outputs["child"] = outputs["parent"], outputs["child"]
        outputs[_URL_NAME] = outputs.pop("parent")
        config["validators"][0]["params"]["parent_table"] = _URL_NAME
        config["relationships"][0]["parent"]["table"] = _URL_NAME
        declared = {}
    config["validators"][0]["params"].update(declared)
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, config)
    assert exc.value.code == _refusal_code()
    assert "CANARY-PW-5521" not in str(exc.value)
    assert "CANARY-PW-5521" not in repr(exc.value)


# --- a declared layout is checked against the calendar and keeps fractions and offsets -------

ISO = {FORMAT_KEY[r]: "%Y-%m-%d" for r in ROLES}


def test_an_impossible_calendar_day_is_a_finding() -> None:
    outputs = _outputs(
        pa.array(["2020-01-01"]),
        pa.array(["2020-12-31"]),
        pa.array(["2020-02-29", "2020-02-30", "2021-02-29", "2020-04-31"]),
    )
    assert _failing(outputs, ISO) == (1, 2, 3)


def test_fractional_seconds_are_kept() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%m-%d %H:%M:%S.%f" for r in ROLES}
    outputs = _outputs(
        pa.array(["2020-01-01 00:00:00.000000"]),
        pa.array(["2020-01-01 00:00:00.500000"]),
        pa.array(["2020-01-01 00:00:00.499999", "2020-01-01 00:00:00.500000"]),
    )
    assert _failing(outputs, layout) == ()
    over = _outputs(
        pa.array(["2020-01-01 00:00:00.000000"]),
        pa.array(["2020-01-01 00:00:00.500000"]),
        pa.array(["2020-01-01 00:00:00.500001"]),
    )
    assert _failing(over, layout) == (0,)


def test_offsets_are_kept() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%m-%dT%H:%M:%S%z" for r in ROLES}
    outputs = _outputs(
        pa.array(["2020-01-01T00:00:00+0000"]),
        pa.array(["2020-01-02T00:00:00+0000"]),
        pa.array(["2020-01-01T01:00:00+0100", "2020-01-01T00:30:00+0100"]),
    )
    assert _failing(outputs, layout) == (1,)


def test_the_parser_message_is_not_shown() -> None:
    outputs = _outputs(pa.array(["2020-01-01"]), pa.array(["2020-12-31"]), pa.array([MARK]))
    report = validate(outputs, _config(ISO))
    assert MARK not in repr(report)


# --- exact comparison: no rounding at a bound, no abort on a bad number --------------------


def _ns(*values: int) -> pa.Array:
    return pa.array(list(values), type=pa.int64()).cast(pa.timestamp("ns"))


def test_one_nanosecond_past_an_inclusive_bound_fails() -> None:
    assert _failing(_outputs(_ns(0), _ns(0), _ns(0, 1, -1))) == (1, 2)


def test_equivalent_instants_agree_on_both_sides_of_the_epoch() -> None:
    for instant in (-1500, 1500):
        start = end = _ns(instant)
        declared = {UNIT_KEY["child"]: "ns"}
        assert _failing(
            _outputs(start, end, pa.array([instant, instant - 1, instant + 1])), declared
        ) == (
            1,
            2,
        )
        micros = {UNIT_KEY["child"]: "us"}
        child = pa.array([instant / 1000, (instant - 1) / 1000])
        assert _failing(_outputs(start, end, child), micros) == (1,)


def test_a_native_and_a_numeric_bound_agree() -> None:
    declared = {UNIT_KEY["start"]: "us", UNIT_KEY["end"]: "us"}
    outputs = _outputs(pa.array([-1]), pa.array([-1]), _ns(-1000, -1001, -999))
    assert _failing(outputs, declared) == (1, 2)


@pytest.mark.parametrize("bad", [1e308, float("nan"), float("inf"), -float("inf"), 5e300])
def test_a_number_out_of_range_or_not_finite_is_a_finding_not_an_abort(bad: float) -> None:
    declared = {UNIT_KEY[r]: "day" for r in ROLES}
    outputs = _outputs(pa.array([18000.0]), pa.array([19000.0]), pa.array([18500.0, bad, None]))
    assert _failing(outputs, declared) == (1,)


def test_a_huge_integer_is_a_finding_not_an_abort() -> None:
    declared = {UNIT_KEY[r]: "day" for r in ROLES}
    outputs = _outputs(pa.array([18000]), pa.array([19000]), pa.array([18500, 2**62]))
    assert _failing(outputs, declared) == (1,)


# --- the engine's type rules decide what is a date, text or number ----------------------------


def test_a_dictionary_of_text_reads_by_its_value_type() -> None:
    child = pa.array(["2020-06-01", "2021-06-01", "2020-06-01"]).dictionary_encode()
    outputs = _outputs(pa.array(["2020-01-01"]), pa.array(["2020-12-31"]), child)
    assert _failing(outputs, ISO) == (1,)


def test_a_dictionary_of_dates_needs_no_layout() -> None:
    child = pa.array([dt.date(2020, 6, 1), dt.date(2021, 6, 1)]).dictionary_encode()
    outputs = _outputs(pa.array([dt.date(2020, 1, 1)]), pa.array([dt.date(2020, 12, 31)]), child)
    assert _failing(outputs) == (1,)


def test_a_decimal_reads_as_a_number_with_a_unit() -> None:
    import decimal

    d = decimal.Decimal
    arr = pa.array([d("18500.5"), d("20000.0")], pa.decimal128(10, 1))
    start = pa.array([d("18000.0")], pa.decimal128(10, 1))
    end = pa.array([d("19000.0")], pa.decimal128(10, 1))
    declared = {UNIT_KEY[r]: "day" for r in ROLES}
    assert _failing(_outputs(start, end, arr), declared) == (1,)
    with pytest.raises(ValidatorStateError):
        validate(_outputs(start, end, arr), _config())


@pytest.mark.parametrize("bad", [pa.array([1], pa.time32("s")), pa.array([1], pa.duration("s"))])
def test_a_time_of_day_or_duration_is_refused_even_with_a_unit(bad: pa.Array) -> None:
    declared = {UNIT_KEY[r]: "s" for r in ROLES}
    with pytest.raises(ValidatorStateError) as exc:
        validate(_outputs(bad, bad, bad), _config(declared))
    assert exc.value.code == _refusal_code()


# --- every role binds before any cell is read ----------------------------------------------


def test_an_undeclared_end_is_refused_before_a_start_conversion_can_fail() -> None:
    declared = {UNIT_KEY["start"]: "day", UNIT_KEY["child"]: "day"}
    outputs = _outputs(pa.array([1e308]), pa.array([3000.0]), pa.array([2000.0]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config(declared))
    assert exc.value.code == _refusal_code()
    assert UNIT_KEY["end"] in str(exc.value)


# --- one decode: the null mask and the instants come from the same array --------------------


def _dictionary(indices: list[int | None], entries: list[Any]) -> pa.Array:
    return pa.DictionaryArray.from_arrays(pa.array(indices, pa.int8()), pa.array(entries))


def test_a_null_index_and_an_index_to_a_null_entry_are_both_skipped() -> None:
    child = _dictionary([0, None, 1, 2], ["2020-06-01", None, "garbage"])
    outputs = _outputs(pa.array(["2020-01-01"]), pa.array(["2020-12-31"]), child)
    assert _failing(outputs, ISO) == (3,)


def test_a_dictionary_of_dates_with_a_null_entry_is_skipped() -> None:
    entries = [dt.date(2020, 6, 1), None, dt.date(2021, 6, 1)]
    child = _dictionary([0, None, 1, 2], entries)
    outputs = _outputs(pa.array([dt.date(2020, 1, 1)]), pa.array([dt.date(2020, 12, 31)]), child)
    assert _failing(outputs) == (3,)


# --- one bind: every role the arriving schema supplies binds before any row is read ----------


def _self_edge_outputs(child: pa.Array) -> dict[str, pa.Table]:
    key = pa.array([2_932_897], type=pa.int32()).cast(pa.date32())  # day 10000: cannot be read
    one = pa.array([1])
    return {"t": pa.table({"id": key, "pid": key, "start": one, "end": one, "d": child})}


def _self_edge_config(declared: dict[str, Any]) -> dict[str, Any]:
    config = _config(declared)
    params = config["validators"][0]["params"]
    params.update(parent_table="t", child_table="t")
    config["relationships"] = [
        {
            "parent": {"table": "t", "columns": ["id"]},
            "children": [{"table": "t", "columns": ["pid"]}],
        }
    ]
    return config


def test_on_a_self_edge_an_undeclared_child_is_refused_before_a_key_is_read() -> None:
    outputs = _self_edge_outputs(pa.array([1]))
    declared = {"window_start_unit": "day", "window_end_unit": "day"}
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _self_edge_config(declared))
    assert exc.value.code == _refusal_code()
    assert "child_unit" in str(exc.value)


def test_an_undeclared_end_is_refused_before_a_parent_key_is_read() -> None:
    one = pa.array([1])
    outputs = _outputs(one, one, one)
    key = pa.array([2_932_897], type=pa.int32()).cast(pa.date32())
    outputs["parent"] = outputs["parent"].set_column(0, "id", key)
    declared = {"window_start_unit": "day", "child_unit": "day"}
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config(declared))
    assert "window_end_unit" in str(exc.value)


# --- a layout must read the same on every host ------------------------------------------------


@pytest.mark.parametrize("layout", ["%Y-%m-%d %Z", "%a %Y-%m-%d", "%d %b %Y", "%c", "%x", "%X"])
def test_a_locale_or_zone_layout_is_refused(layout: str) -> None:
    declared = {FORMAT_KEY[r]: layout for r in ROLES}
    outputs = _outputs(pa.array(["a"]), pa.array(["a"]), pa.array(["a"]))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config(declared))
    assert exc.value.code == _refusal_code()
    assert "%Y %y %m %d" in str(exc.value)


def test_a_percent_sign_in_a_layout_is_allowed() -> None:
    declared = {FORMAT_KEY[r]: "%Y-%m-%d%%" for r in ROLES}
    outputs = _outputs(
        pa.array(["2020-01-01%"]), pa.array(["2020-12-31%"]), pa.array(["2020-06-01%"])
    )
    assert _failing(outputs, declared) == ()


# --- an ordinal day is checked against its own year -------------------------------------------


def test_an_ordinal_past_the_end_of_its_year_is_a_finding() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%j" for r in ROLES}
    leap = _outputs(
        pa.array(["2020-001"]), pa.array(["2020-366"]), pa.array(["2020-366", "2020-005"])
    )
    assert _failing(leap, layout) == ()
    jan_first = _outputs(
        pa.array(["2022-001"]), pa.array(["2022-001"]), pa.array(["2021-366", "2022-001"])
    )
    assert _failing(jan_first, layout) == (0,)


# --- the range decision comes after the offset ------------------------------------------------


def test_an_instant_past_year_9999_after_its_offset_is_a_bad_cell() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%m-%dT%H:%M:%S%z" for r in ROLES}
    edge = "9999-12-31T23:59:59-0100"
    outputs = _outputs(pa.array([edge]), pa.array([edge]), pa.array([edge]))
    assert _failing(outputs, layout) == (0,)
    ok = "9999-12-31T23:59:59+0000"
    assert _failing(_outputs(pa.array([ok]), pa.array([ok]), pa.array([ok])), layout) == ()


# --- one layout tokenizer: literals, directives and a doubled percent -------------------------


def test_an_escaped_percent_before_j_is_a_literal_not_an_ordinal() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%m-%d%%j" for r in ROLES}
    outputs = _outputs(
        pa.array(["2020-1-1%j"]), pa.array(["2020-12-31%j"]), pa.array(["2020-6-1%j", "2021-6-1%j"])
    )
    assert _failing(outputs, layout) == (1,)


def test_an_ordinal_in_the_first_year_reads_the_same_on_every_host() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%j" for r in ROLES}
    one = pa.array(["0001-001"])
    assert _failing(_outputs(one, one, one), layout) == ()


def test_an_ordinal_day_does_not_depend_on_host_padding() -> None:
    layout = {FORMAT_KEY[r]: "%Y-%j" for r in ROLES}
    outputs = _outputs(
        pa.array(["2020-1"]), pa.array(["2020-366"]), pa.array(["2020-60", "2020-5"])
    )
    assert _failing(outputs, layout) == ()


@pytest.mark.parametrize("values", [[], ["2020-2020"]])
def test_a_repeated_directive_is_refused_on_empty_and_populated_columns(values: list[str]) -> None:
    child = pa.array(values, type=pa.string())
    outputs = _outputs(pa.array([1]), pa.array([1]), child)
    declared = {"window_start_unit": "day", "window_end_unit": "day", "child_format": "%Y-%Y"}
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config(declared))
    assert exc.value.code == _refusal_code()
    assert "child_format" in str(exc.value)


def test_a_repeated_escaped_percent_is_valid() -> None:
    layout = {FORMAT_KEY[r]: "%Y%%%%" for r in ROLES}
    outputs = _outputs(pa.array(["2020%%"]), pa.array(["2020%%"]), pa.array(["2020%%"]))
    assert _failing(outputs, layout) == ()


# --- a missing foreign key column never hides an undeclared child date ------------------------


def test_on_a_self_edge_a_missing_fk_column_does_not_hide_an_undeclared_child() -> None:
    outputs = _self_edge_outputs(pa.array([1]))
    outputs["t"] = outputs["t"].drop(["pid"])
    declared = {"window_start_unit": "day", "window_end_unit": "day"}
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _self_edge_config(declared))
    assert exc.value.code == _refusal_code()
    assert "child_unit" in str(exc.value)


def test_a_declared_child_with_a_missing_fk_column_is_still_skipped() -> None:
    one = pa.array([1])
    outputs = _outputs(one, one, one)
    outputs["child"] = outputs["child"].drop(["pid"])
    report = validate(outputs, _config({UNIT_KEY[r]: "day" for r in ROLES}))
    assert report.passed is True


# --- the range is half open at the first nanosecond of year 10000 -----------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [("253402300799999999999.5", ()), ("253402300800000000000.0", (0,))],
)
def test_the_upper_bound_is_half_open(value: str, expected: tuple[int, ...]) -> None:
    import decimal

    cell = pa.array([decimal.Decimal(value)], type=pa.decimal128(22, 1))
    declared = {UNIT_KEY[r]: "ns" for r in ROLES}
    assert _failing(_outputs(cell, cell, cell), declared) == expected


# --- one parse decides the ordinal: adjacent fields and one source per calendar quantity ------

_NATIVE_START = pa.array([dt.datetime(2020, 1, 1)])
_NATIVE_END = pa.array([dt.datetime(2022, 12, 31)])


@pytest.mark.parametrize(
    ("layout", "cell", "expected"),
    [
        ("%Y-%H%j", "2021-1366", ()),  # hour 13, day 66: no 366 to roll
        ("%Y-%H%j%M", "2021-1236612", (0,)),  # hour 12, day 366, minute 12: rolls past 2021
        ("%Y-%H%j%M", "2020-1236612", ()),  # the same digits in a leap year
        ("%y-%j", "21-365", ()),
        ("%y-%j", "21-366", (0,)),
        ("%Y-%j", "2020-366", ()),
    ],
)
def test_the_ordinal_comes_from_the_one_parse(
    layout: str, cell: str, expected: tuple[int, ...]
) -> None:
    outputs = _outputs(_NATIVE_START, _NATIVE_END, pa.array([cell]))
    assert _failing(outputs, {"child_format": layout}) == expected


@pytest.mark.parametrize(
    "layout",
    ["%Y-%m-%d-%j", "%Y-%y-%j", "%Y-%y", "%Y-%j-%d", "%Y-%m-%j", "%y-%Y"],
)
@pytest.mark.parametrize("values", [[], ["2020-02-31-060"]])
def test_a_layout_with_two_sources_for_one_quantity_is_refused(
    layout: str, values: list[str]
) -> None:
    outputs = _outputs(_NATIVE_START, _NATIVE_END, pa.array(values, type=pa.string()))
    with pytest.raises(ValidatorStateError) as exc:
        validate(outputs, _config({"child_format": layout}))
    assert exc.value.code == _refusal_code()
    assert "child_format" in str(exc.value)
