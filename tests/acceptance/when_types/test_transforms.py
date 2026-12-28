"""The `filter` and `derive` transforms: text joins to text, and two types are refused."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, apply_table_transforms, run_config_only_checks
from tests.acceptance.when_types._job import SECRETS, Sink, facts, job, run

ROUTES = ["default", "full_frame", "sequential"]
PEOPLE = pa.table(
    {
        "first": ["Ann", "Bob", None, "Cy"],
        "last name": ["Lee", "Ray", "Poe", "Fox"],
        "age": ["30", "7", "18", "9"],
        "n": pa.array([30, 7, 18, None]),
        "z": SECRETS,
    }
)
TYPED = PEOPLE.append_column("day", pa.array([1, 2, 3, 4], pa.date32())).append_column(
    "ok", pa.array([True, False, True, True])
)


def _filter(expression: str) -> list[dict[str, Any]]:
    return [{"op": "filter", "expression": expression}]


def _derive(expression: str, column: str = "made") -> list[dict[str, Any]]:
    return [{"op": "derive", "column": column, "expression": expression}]


def _config(tmp_path: Path, ops: list[dict[str, Any]], route: str = "", fmt: str = "csv") -> Any:
    table = PEOPLE if fmt == "csv" else TYPED
    made = [op["column"] for op in ops if op["op"] == "derive"]
    config = job(tmp_path, fmt, table, "", transforms=ops, edge=route == "sequential")
    for entry in config["tables"][-1]["columns"]:
        if entry["name"] == "z":
            entry.update(strategy="passthrough")
    for column in made:
        config["tables"][-1]["columns"].append({"name": column, "strategy": "passthrough"})
    return config


def _column(config: Any, route: str, name: str) -> list[Any]:
    return list(run(config, route).outputs["t"][name].to_pylist())


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("fmt", ["csv", "parquet"])
@pytest.mark.parametrize(
    ("expression", "made"),
    [
        ("first + ' ' + `last name`", ["Ann Lee", "Bob Ray", None, "Cy Fox"]),
        ("first + `last name`", ["AnnLee", "BobRay", None, "CyFox"]),
        ("'Dr ' + `last name`", ["Dr Lee", "Dr Ray", "Dr Poe", "Dr Fox"]),
        ("first + ' ' + `last name` == 'Ann Lee'", [True, False, False, False]),
    ],
)
def test_text_joins_to_text(
    expression: str, made: list[Any], fmt: str, route: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, _derive(expression), route, fmt)
    run_config_only_checks(config, sources=facts(config))
    got = _column(config, route, "made")
    if fmt == "csv":  # a CSV has no null text: an empty cell joins as empty text or as missing
        got, made = got[:2] + got[3:], made[:2] + made[3:]
    assert got == made


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("fmt", "expression", "kept"),
    [
        ("csv", "age == '7'", ["s1"]),
        ("csv", "age != '7' and first == 'Ann'", ["s0"]),
        ("csv", "(age == '7') | (age == '9')", ["s1", "s3"]),
        ("csv", "first != 'a`b' and `last name` == 'Ray'", ["s1"]),
        ("csv", "first != 'a\\'`b' and `last name` == 'Ray'", ["s1"]),
        ("parquet", "n >= 18", ["s0", "s2"]),
        ("parquet", "n * 2 > 20 and age == '30'", ["s0"]),
        ("parquet", "n >= 18 & ok == True", ["s0", "s2"]),
        ("parquet", "ok == True", ["s0", "s2", "s3"]),
        ("parquet", "abs(n) == 7", ["s1"]),
        ("parquet", "first + 'x' == 'Bobx'", ["s1"]),
    ],
)
def test_a_filter_of_one_type_keeps_its_rows(
    fmt: str, expression: str, kept: list[str], route: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, _filter(expression), route, fmt)
    run_config_only_checks(config, sources=facts(config))
    assert _column(config, route, "z") == kept


REFUSED = [
    ("csv", _filter("age >= 18"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("first != 'TEST' and age >= 18"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("(age == 7) | (first == 'Ann')"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("first == 'Ann' & age == 7"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("age in [7, 9]"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("7 != age"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("`last name` == 7"), 0, "last name", "Put the number in quotes"),
    ("csv", _derive("age * 2"), 0, "age", "calculates with a text column"),
    ("csv", _derive("age + 1"), 0, "age", "calculates with a text column"),
    ("csv", _derive("-age"), 0, "age", "calculates with a text column"),
    ("csv", _filter("abs(age) > 3"), 0, "age", "calculates with a text column"),
    ("csv", _derive("first + `last name`") + _filter("made > 3"), 1, "made", "in quotes"),
    ("parquet", _filter("n == '7'"), 0, "n", "Remove the quotes"),
    ("parquet", _filter("ok == 'True'"), 0, "ok", "without quotes"),
    ("parquet", _filter("day >= '1970-01-02'"), 0, "day", "Use a timestamp column"),
    ("csv", _derive("age == 7"), 0, "age", "Put the number in quotes"),
    ("parquet", _derive("n == '7'"), 0, "n", "Remove the quotes"),
    ("csv", _derive("age in ['7', 9]"), 0, "age", "Put the number in quotes"),
    ("csv", _derive("first == None"), 0, "first", "Leave it out"),
    ("csv", _derive("first == 'Ann' or age != 7"), 0, "age", "Put the number in quotes"),
    ("parquet", _derive("ok == 'True'"), 0, "ok", "without quotes"),
    ("parquet", _derive("day == 'someday'"), 0, "day", "YYYY-MM-DD"),
    ("parquet", _derive("day == 2"), 0, "day", "YYYY-MM-DD"),
    ("csv", _derive("first + 'x' in [7]"), 0, "first", "Put the number in quotes"),
    ("csv", _filter("first + `last name` == 7"), 0, "first", "Put the number in quotes"),
    ("parquet", _derive("n * 2 == '14'"), 0, "n", "Remove the quotes"),
    ("parquet", _derive("abs(n) in [7, '7']"), 0, "n", "Remove the quotes"),
    ("csv", _derive("age in [1 + 1]"), 0, "age", "Put the number in quotes"),
    ("csv", _derive("age in ['a' + 'b']"), 0, "age", "Leave it out"),
    ("parquet", _derive("n + 'x'"), 0, "n", "Remove the quotes"),
    ("csv", _filter("age in [7, None]"), 0, "age", "Put the number in quotes"),
    ("csv", _filter("age in [None, 7]"), 0, "age", "Leave it out"),
    ("csv", _filter("age in ['7', first]"), 0, "age", "Leave it out"),
    ("csv", _filter("first == None"), 0, "first", "Leave it out"),
    ("parquet", _filter("n not in [7, None]"), 0, "n", "Leave it out"),
    ("parquet", _filter("ok in [True, b'x']"), 0, "ok", "Leave it out"),
    ("parquet", _derive("n * 2") + _filter("made == '14'"), 1, "made", "Remove the quotes"),
]


@pytest.mark.parametrize("route", ["validate", *ROUTES])
@pytest.mark.parametrize(("fmt", "ops", "step", "column", "edit"), REFUSED)
def test_two_types_are_refused_with_the_edit(
    fmt: str,
    ops: list[dict[str, Any]],
    step: int,
    column: str,
    edit: str,
    route: str,
    tmp_path: Path,
) -> None:
    config = _config(tmp_path, ops, route, fmt)
    sink = Sink()
    with pytest.raises(PlanCompileError) as caught:
        if route == "validate":
            run_config_only_checks(config, sources=facts(config))
        else:
            run(config, route, sink=sink)
    error = caught.value
    assert error.code == "expression_literal_type_mismatch"
    assert error.path == f"tables.t.transforms[{step}].expression"
    assert error.reference == column
    assert edit in str(error)
    assert ops[step]["expression"] not in str(error)
    assert sink.written == []


def test_a_number_type_of_the_column_does_not_reach_a_transform(tmp_path: Path) -> None:
    """The declared cast runs after the transforms, so the filter still reads text."""
    config = _config(tmp_path, _filter("age >= 18"))
    config["tables"][0]["columns"][2].update(
        logical_type="integer",
        parse_format={"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
    )
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config)
    assert caught.value.code == "expression_literal_type_mismatch"


# A comparison in every place where an expression can hold one.
PLACES = [
    *("{}", "not {}", "~{}", "{} and ok", "ok or {}", "({}) == ok", "ok in [{}]", "1 < n < ({})"),
    *(
        "ok.where({}, False)",
        "ok.where(ok, other={})",
        "({}).astype('int8')",
        "ok[{}]",
        "ok[0:({})]",
    ),
    *(
        "abs(x=({}))",
        "abs(n * ({}))",
        "abs(n + abs({}))",
        "-({})",
        "ok.where(ok.where({}, True), False)",
    ),
    *("(first.str.upper() == 'X') | ({})", "n if {} else 1", "{{{}}}", "({}, 1)"),
]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize(("wrong", "column"), [("age == 7", "age"), ("n in ['7']", "n")])
@pytest.mark.parametrize("op", [_filter, _derive])
def test_a_comparison_is_judged_in_every_place(
    op: Any, wrong: str, column: str, place: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, op(place.format(f"({wrong})")), fmt="parquet")
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config, sources=facts(config))
    assert caught.value.code == "expression_literal_type_mismatch"
    assert caught.value.reference == column
    with pytest.raises(Exception) as ran:
        apply_table_transforms(config, "t", TYPED)
    assert getattr(ran.value, "code", None) == "expression_literal_type_mismatch"


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("expression", "made"),
    [
        ("day == '1970-01-02'", [True, False, False, False]),
        ("day in ['1970-01-02', '1970-01-05']", [True, False, False, True]),
        ("n in [3 + 4, 2 * 9]", [False, True, True, False]),
        ("n in [-(1 - 8), 5]", [False, True, False, False]),
        ("n in {7, 18}", [False, True, True, False]),
        ("n not in {7}", [True, False, True, True]),
        ("first in {'Ann'}", [True, False, False, False]),
        ("ok == {True}", [True, False, True, True]),
        ("day in {'1970-01-02'}", [True, False, False, False]),
        ("n * 2 == 14", [False, True, False, False]),
    ],
)
def test_a_derive_of_one_type_gives_its_answers(
    expression: str, made: list[bool], route: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, _derive(expression), route, "parquet")
    run_config_only_checks(config, sources=facts(config))
    assert _column(config, route, "made") == made


@pytest.mark.parametrize("ops", [_derive("age == 7"), _filter("age == 7")])
def test_a_csv_column_that_is_not_listed_is_text_too(
    ops: list[dict[str, Any]], tmp_path: Path
) -> None:
    config = _config(tmp_path, ops)
    columns = config["tables"][0]["columns"]
    columns[:] = [c for c in columns if c["name"] in ("z", "made")]
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config)
    assert caught.value.reference == "age"


def test_a_name_that_is_not_a_source_column_is_not_taken_for_text(tmp_path: Path) -> None:
    dropped: list[dict[str, Any]] = [{"op": "drop_column", "columns": ["age"]}]
    for ops in (
        _filter("index >= 2"),
        _derive("index % 2", "even") + _filter("even == 0"),
        dropped + _derive("index + 1", "age") + _filter("age > 2"),
        dropped + _filter("age == 7"),  # the run refuses the name, and no type is known for it
    ):
        config = _config(tmp_path, [])
        columns = config["tables"][0]["columns"]
        columns[:] = [c for c in columns if c["name"] == "z"]
        config["tables"][0]["transforms"] = ops
        run_config_only_checks(config)


@pytest.mark.parametrize("ops", [_filter("age == 7"), _derive("age == 7")])
def test_the_values_are_judged_where_no_schema_was(
    ops: list[dict[str, Any]], tmp_path: Path
) -> None:
    """The public transform entry compiles nothing."""
    config = _config(tmp_path, ops)
    with pytest.raises(Exception) as caught:
        apply_table_transforms(config, "t", PEOPLE)
    error = caught.value
    assert getattr(error, "code", None) == "expression_literal_type_mismatch"
    assert "age" in str(error) and "7" not in str(error)


@pytest.mark.parametrize("name", ["_v0", "_v1", "_q0"])
def test_a_name_that_is_no_column_reads_no_other_column(name: str, tmp_path: Path) -> None:
    config = _config(tmp_path, _filter(f"`last name` == 'Lee' or {name} == 'Ann'"))
    with pytest.raises(Exception) as caught:
        run(config, "full_frame")
    assert getattr(caught.value, "code", None) == "filter_expression_error"
