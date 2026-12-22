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
