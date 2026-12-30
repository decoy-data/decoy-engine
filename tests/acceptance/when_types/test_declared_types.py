"""A transform reads a CSV column by its declared `logical_type`, and the table keeps its text."""

from __future__ import annotations

import datetime as dt
import decimal
import random
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError, apply_table_transforms, run_config_only_checks
from decoy_engine.config import FilterOp, SortOp, parse_ops, typed_source_columns
from decoy_engine.execution._transforms import apply_transform
from decoy_engine.execution._when_gate import _eval_predicate
from tests.acceptance.when_types._job import SECRETS, Sink, facts, job, run

ROUTES = ["default", "full_frame", "sequential"]
BIG = 2**53
INT = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
UINT = {**INT, "parse_format": {**INT["parse_format"], "signed": False}}  # type: ignore[dict-item]
DAY = {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}}
MONEY = {
    "logical_type": "decimal",
    "parse_format": {"id": "decimal/plain/v1", "precision": 38, "scale": 2},
}
NA = {"sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}}


def _table(cells: list[Any], **extra: Any) -> pa.Table:
    return pa.table({"k": cells, "z": SECRETS[: len(cells)], **extra})


def _config(
    folder: Path,
    cells: list[Any],
    ops: list[dict[str, Any]],
    declared: dict[str, Any] = INT,
    *,
    route: str = "",
    **extra: Any,
) -> dict[str, Any]:
    typed = {"k": {**declared, "error_policy": declared.get("error_policy", "fail")}}
    table = _table(cells, **extra)
    config = job(folder, "csv", table, "", declared=typed, edge=route == "sequential")
    entry = config["tables"][-1]
    for column in entry["columns"]:
        if column["name"] == "z":
            column.update(strategy="passthrough")
    entry["columns"] += [
        {"name": op["column"], "strategy": "passthrough"} for op in ops if op["op"] == "derive"
    ]
    entry["transforms"] = ops
    return config


def _filter(expression: str) -> dict[str, Any]:
    return {"op": "filter", "expression": expression}


def _derive(expression: str, column: str = "made") -> dict[str, Any]:
    return {"op": "derive", "column": column, "expression": expression}


def _out(config: dict[str, Any], route: str = "full_frame", name: str = "z") -> list[Any]:
    run_config_only_checks(config)
    return list(run(config, route).outputs["t"][name].to_pylist())


DAYS = ["2024-01-30", "2024-01-31", "2024-02-01"]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("declared", "cells", "expression", "rows"),
    [
        (INT, ["10", "9", "007", "18"], "k >= 10", [0, 3]),
        (INT, ["10", "9", "007", "18"], "k == 7", [2]),
        (INT, ["10", "9", "007", "18"], "k * 2 in [14, 36]", [2, 3]),
        (INT, [str(BIG), str(BIG + 1), "", "5"], f"k == {BIG + 1}", [1]),
        (INT, [str(BIG), str(BIG + 1), "8", "5"], f"k > {BIG}", [1]),
        (UINT, [str(2**63), str(2**63 + 1), "8", "5"], f"k == {2**63 + 1}", [1]),
        (UINT, [str(2**63), str(2**63 + 1), "8", "5"], f"k > {2**63}", [1]),
        (DAY, DAYS, "k >= '2024-01-31'", [1, 2]),
        (DAY, DAYS, "k in ['2024-01-30', '2024-02-01']", [0, 2]),
        (MONEY, ["1.10", "1.11", "2.00"], "k == 1.10", [0]),
        (MONEY, ["1.10", "1.11", "2.00"], "k in [1.1, 2]", [0, 2]),
        (MONEY, ["1.10", "1.11", "2.00"], "k > 1.10", [1, 2]),
        (MONEY, ["1.10", "-1.10", "2.00"], "k == -1.10", [1]),
        (MONEY, ["1.10", "-1.10", "2.00"], "k in [1 + 1, -1.1]", [1, 2]),
        (
            MONEY,
            ["123456789012345678901.01", "123456789012345678901.02", "1.00"],
            "k == 123456789012345678901.02",
            [1],
        ),
        ({**INT, **NA}, ["7", "NA", "9"], "k != 7", [1, 2]),
        ({**INT, **NA}, ["7", "NA", "9"], "k == k", [0, 2]),
    ],
)
def test_a_filter_reads_the_declared_type(
    declared: dict[str, Any],
    cells: list[str],
    expression: str,
    rows: list[int],
    route: str,
    tmp_path: Path,
) -> None:
    declared = {**declared, "error_policy": "null"} if "" in cells else declared
    config = _config(tmp_path, cells, [_filter(expression)], declared, route=route)
    assert _out(config, route) == [SECRETS[i] for i in rows]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("declared", "cells", "expression", "made"),
    [
        (INT, ["007", "9"], "k * 2", [14, 18]),
        (INT, ["007", "9"], "k", [7, 9]),
        (INT, [str(BIG + 1), "9"], "k + 1", [BIG + 2, 10]),
        (UINT, [str(2**63), "9"], "k + 1", [2**63 + 1, 10]),
        (UINT, [str(2**63), "NA"], "k + 1", [2**63 + 1, None]),
        (INT, ["007", "9"], "k == 7", [True, False]),
        (DAY, DAYS, "k == '2024-01-31'", [False, True, False]),
        (DAY, DAYS, "k", [dt.date.fromisoformat(d) for d in DAYS]),
    ],
)
def test_a_derive_reads_the_declared_type(
    declared: dict[str, Any],
    cells: list[str],
    expression: str,
    made: list[Any],
    route: str,
    tmp_path: Path,
) -> None:
    declared = {**declared, **NA} if "NA" in cells else declared
    config = _config(tmp_path, cells, [_derive(expression)], declared, route=route)
    assert _out(config, route, "made") == made


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("by", [["k", "tie"], ["k", "k", "tie", "k"]], ids=["keys", "a key again"])
def test_a_sort_orders_by_the_declared_type_and_the_table_keeps_its_text(
    by: list[str], route: str, tmp_path: Path
) -> None:
    """The dedupe after the sort still sees 007 and 7 as two texts."""
    ops = [
        {"op": "sort", "by": by, "ascending": [name != "tie" for name in by]},
        _derive("k + 1"),
        {"op": "dedupe", "columns": ["k"]},
    ]
    declared = {"k": {**INT, **NA, "error_policy": "fail"}}
    cells = ["10", "007", "NA", "7", "9", "7"]
    table = pa.table({"k": cells, "tie": list("aabcab"), "id": list("ABCDEF")})
    config = job(tmp_path, "csv", table, "", declared=declared, edge=route == "sequential")
    entry = config["tables"][-1]
    entry["columns"].append({"name": "made", "strategy": "passthrough"})
    entry["transforms"] = ops
    out = run(config, route).outputs["t"]
    assert out["id"].to_pylist() == ["D", "B", "E", "A", "C"]
    assert out["k"].to_pylist() == [7, 7, 9, 10, None]
    assert out["made"].to_pylist() == [8, 8, 10, 11, None]
    assert apply_table_transforms(config, "t", table)["k"].to_pylist() == [
        *("7", "007", "9", "10", "NA")
    ]


def test_a_sort_may_name_a_key_twice_without_any_declaration() -> None:
    frame = pd.DataFrame({"n": [2, 1, 2], "m": [1, 1, 0]})
    op = SortOp(op="sort", by=["n", "n", "m"], ascending=[True, False, True])
    assert apply_transform(frame, op).index.tolist() == [1, 2, 0]


COPIES: dict[str, tuple[pa.DataType, dict[str, Any] | None, str]] = {
    "decimal": (pa.decimal128(38, 2), MONEY, "1.10"),
    "date": (pa.date32(), DAY, "2024-01-31"),
    "integer": (pa.int64(), INT, "7"),
    "unsigned": (pa.uint64(), UINT, "7"),
    "text": (pa.string(), None, "a"),
}


@pytest.mark.parametrize("rows", ["value", "blank", "none"])
@pytest.mark.parametrize("kind", COPIES)
def test_a_copy_has_the_type_of_its_column(kind: str, rows: str) -> None:
    arrow_type, declared, cell = COPIES[kind]
    ops = [_derive("k"), _derive("made", "again")]
    column = {"name": "k", "strategy": "passthrough", **(declared or {}), "error_policy": "fail"}
    if declared is None:
        column.pop("error_policy")
    config = {"version": 2, "tables": [{"name": "t", "columns": [column], "transforms": ops}]}
    cells = {"value": [cell], "blank": [None, None], "none": []}[rows]
    out = apply_table_transforms(config, "t", pa.table({"k": pa.array(cells, pa.string())}))
    assert (out.schema.field("made").type, out.schema.field("again").type) == (arrow_type,) * 2
    assert out["made"].null_count == (2 if rows == "blank" else 0)


@pytest.mark.parametrize(
    "kind",
    [
        *(pa.int8(), pa.int16(), pa.int32(), pa.int64(), pa.uint8(), pa.uint16()),
        *(pa.uint32(), pa.uint64(), pa.float32(), pa.date64(), pa.timestamp("ms", tz="UTC")),
        *(pa.large_string(), pa.binary(), pa.time32("s"), pa.bool_(), pa.decimal128(9, 2)),
    ],
    ids=str,
)
def test_a_copy_of_a_native_column_has_its_type(kind: pa.DataType) -> None:
    config = {
        "version": 2,
        "tables": [{"name": "t", "columns": [{"name": "k", "strategy": "passthrough"}]}],
    }
    config["tables"][0]["transforms"] = [_derive("k")]  # type: ignore[index]
    for column in (pa.nulls(2, kind), pa.nulls(0, kind)):
        out = apply_table_transforms(config, "t", pa.table({"k": column}))
        assert out.schema.field("made").type == kind


# ---------------------------------------------------------------------------
# The spelling of a number decides, in every decimal context of the caller.
# ---------------------------------------------------------------------------

TRAPS = {
    "default": decimal.Context(),
    "nothing trapped": decimal.Context(prec=3, traps=[]),
    "floats trapped": decimal.Context(prec=3, traps=[decimal.FloatOperation, decimal.Inexact]),
}


def _chosen(frame: pd.DataFrame, condition: str, surface: str) -> list[int]:
    if surface == "when":
        mask = _eval_predicate(frame, condition, "redact", column="z")
        return [i for i, hit in enumerate(mask.tolist()) if hit]
    op = FilterOp(op="filter", expression=condition)
    return list(apply_transform(frame, op).index.tolist())


@pytest.mark.parametrize("surface", ["when", "filter"])
@pytest.mark.parametrize("context", TRAPS)
def test_a_decimal_context_of_the_caller_changes_no_answer(context: str, surface: str) -> None:
    frame = pd.DataFrame({"rate": [1.0, 2.0], "price": [Decimal("1.10"), Decimal("2.00")]})
    with decimal.localcontext(TRAPS[context]):
        assert _chosen(frame, "rate > 1.5", surface) == [1]
        assert _chosen(frame, "price > 1.10", surface) == [1]
        assert _chosen(frame, "price in [1.10, 7.5]", surface) == [0]
        assert _chosen(frame, "price > 1e-9999", surface) == [0, 1]


@pytest.mark.parametrize("number", ["1e-1000000000", "1E+0000000001", "1e0000000001"])
@pytest.mark.parametrize(
    "form", ["k > ({} + 0)", "abs(k * {}) > 1", "k in [2 * {}]", "k == 7 or 1 < {}", "k + {}"]
)
@pytest.mark.parametrize("op", [_filter, _derive])
def test_a_long_exponent_is_refused_wherever_it_stands(
    op: Any, form: str, number: str, tmp_path: Path
) -> None:
    step = op(form.format(number))
    config = _config(tmp_path, ["7", "9"], [step])
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config)
    assert caught.value.code == "expression_literal_type_mismatch"
    assert "exponent" in str(caught.value) and "000" not in str(caught.value)
    with pytest.raises(Exception) as ran:
        apply_table_transforms(config, "t", _table(["7", "9"]))
    assert getattr(ran.value, "code", None) == "expression_literal_type_mismatch"


def test_a_hexadecimal_number_has_no_exponent() -> None:
    frame = pd.DataFrame({"k": [0xE0000000000, 1]})
    assert _chosen(frame, "k == 0xe0000000000", "filter") == [0]


@pytest.mark.parametrize("context", TRAPS)
@pytest.mark.parametrize(
    "number", ["1e-999999999999999999999", "-1e-999999999999", "1e-0000000001"]
)
def test_an_exponent_out_of_range_is_refused_and_not_repeated(number: str, context: str) -> None:
    frame = pd.DataFrame({"price": [Decimal("2.00")]})
    with decimal.localcontext(TRAPS[context]):
        for surface, code in (
            ("when", "when_outside_closed_grammar"),
            ("filter", "expression_literal_type_mismatch"),
        ):
            for condition in (f"price > {number}", f"price in [{number}]"):
                with pytest.raises(Exception) as caught:
                    _chosen(frame, condition, surface)
                assert getattr(caught.value, "code", None) == code
                assert "999" not in str(caught.value) and "000" not in str(caught.value)


@pytest.mark.parametrize("blank", [False, True])
@pytest.mark.parametrize("surface", ["when", "filter"])
@pytest.mark.parametrize(
    ("condition", "rows"),
    [
        (f"k == {BIG}.0", [0]),
        (f"k != {BIG}.0", [1, 2]),
        (f"k in [{BIG}.0, 7]", [0]),
        (f"k == {BIG + 1}", [1]),
        (f"k in [{BIG + 1}, 5.0]", [1, 2]),
        (f"k > {BIG}.0", [1]),
        (f"k <= {BIG}.0", [0, 2]),
        (f"k == {BIG + 1}.0", [0]),  # a literal with a fraction is its float
        (f"k not in [{BIG + 1}.0, 5]", [1]),
        ("k == 5.5", []),
        ("k > 4.5", [0, 1, 2]),
        ("5.5 > k", [2]),
        ("k < 1e30", [0, 1, 2]),
    ],
)
def test_an_integer_compares_exactly_with_a_number_that_has_a_fraction(
    condition: str, rows: list[int], surface: str, blank: bool
) -> None:
    cells = [BIG, BIG + 1, 5, *([None] if blank else [])]
    chosen = "!=" in condition or "not in" in condition
    want = rows + ([3] if blank and chosen else [])
    for dtype in ("Int64", "UInt64", "object", *(() if blank else ("int64", "uint64"))):
        frame = pd.DataFrame({"k": pd.array(cells, dtype=dtype)})
        assert _chosen(frame, condition, surface) == want, dtype
    for kind in (np.int64, np.uint64):
        boxed = pd.Series([None if c is None else kind(c) for c in cells], dtype=object)
        assert _chosen(pd.DataFrame({"k": boxed}), condition, surface) == want, kind


# ---------------------------------------------------------------------------
# Which column a declaration belongs to, and what is not read.
# ---------------------------------------------------------------------------


def test_a_declaration_of_a_made_column_is_applied_after_the_transforms(tmp_path: Path) -> None:
    ops = [_derive("digits + ''"), _filter("made == '007'")]
    config = _config(tmp_path, ["1", "2"], ops, digits=["007", "9"])
    config["tables"][0]["columns"][-1].update({**INT, "error_policy": "fail"})
    assert _out(config, name="made") == [7]


def test_a_declaration_belongs_to_the_column_that_is_left() -> None:
    table = {"columns": [{"name": "k", "logical_type": "integer"}, {"name": "z"}]}
    drop, derive = {"op": "drop_column", "columns": ["k"]}, _derive("z", "k")
    for ops, typed in (([], {"k"}), ([drop], set()), ([drop, derive], set())):
        assert typed_source_columns(table, ["k", "z"], parse_ops(ops)) == typed


def test_a_called_function_is_no_read_of_a_column_with_its_name(tmp_path: Path) -> None:
    table = pa.table({"n": ["5", "6"], "abs": ["1", "bad"], "z": SECRETS[:2]})
    typed = {"n": {**INT, "error_policy": "fail"}, "abs": {**INT, "error_policy": "fail"}}
    config = job(tmp_path, "csv", table, "", declared=typed)
    entry = config["tables"][0]
    entry["columns"][2].update(strategy="passthrough")
    for expression, stops in (("abs(n)", False), ("n + `abs`", True)):
        entry["transforms"] = [_derive(expression), {"op": "limit", "n": 1}]
        if stops:
            with pytest.raises(Exception) as caught:
                apply_table_transforms(config, "t", table)
            assert type(caught.value).__name__ == "DeclaredCastValueError"
        else:
            assert apply_table_transforms(config, "t", table)["made"].to_pylist() == [5]


REFUSED = [
    (_filter("k == '007'"), "Write a number without quotes"),
    (_derive("k == '007'"), "Write a number without quotes"),
    (_filter("k != 'n/a'"), "Write a number without quotes"),
    (_derive("'x' + k"), "logical_type: string"),
    (_filter("k == printed"), "declare the text column"),
    (_derive("printed != k"), "declare the text column"),
]


@pytest.mark.parametrize("route", ["validate", *ROUTES])
@pytest.mark.parametrize(("op", "edit"), REFUSED)
def test_text_beside_a_declared_number_is_refused(
    op: dict[str, Any], edit: str, route: str, tmp_path: Path
) -> None:
    config = _config(tmp_path, ["007", "9"], [op], route=route, printed=["007", "9"])
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config) if route == "validate" else run(config, route)
    assert caught.value.code == "expression_literal_type_mismatch"
    assert edit in str(caught.value)


def test_a_day_that_is_none_is_refused(tmp_path: Path) -> None:
    config = _config(tmp_path, DAYS, [_filter("k >= '2024-02-30'")], DAY)
    with pytest.raises(PlanCompileError) as caught:
        run_config_only_checks(config)
    assert "YYYY-MM-DD" in str(caught.value) and "02-30" not in str(caught.value)


# ---------------------------------------------------------------------------
# A cell that does not parse.
# ---------------------------------------------------------------------------

BAD = ["20", "planted-value", "18"]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    "op", [_filter("k >= 18"), _derive("k + 1"), {"op": "sort", "by": ["k"], "ascending": True}]
)
def test_fail_stops_at_the_first_read_with_the_code_of_the_cast(
    op: dict[str, Any], route: str, tmp_path: Path, caplog: Any
) -> None:
    sink = Sink()
    with pytest.raises(Exception) as untyped:
        run(_config(tmp_path, BAD, [], route=route), route)
    with pytest.raises(Exception) as caught:
        run(_config(tmp_path, BAD, [op], route=route), route, sink=sink)
    assert type(caught.value) is type(untyped.value)
    assert caught.value.code == untyped.value.code  # type: ignore[attr-defined]
    assert "planted" not in str(caught.value) and "planted" not in caplog.text
    assert sink.commits == 0


def test_a_bad_row_that_is_gone_before_the_first_read_does_not_stop(tmp_path: Path) -> None:
    config = _config(tmp_path, BAD, [_filter("z != 's1'"), _filter("k >= 20")])
    assert _out(config) == ["s0"]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(
    ("expression", "rows", "emptied"), [("k >= 18", [0, 2], 0), ("k != 18", [0, 1], 1)]
)
def test_null_reads_an_empty_cell_and_the_cast_counts_the_row_that_is_left(
    expression: str, rows: list[int], emptied: int, route: str, tmp_path: Path
) -> None:
    declared = {**INT, "error_policy": "null"}
    result = run(_config(tmp_path, BAD, [_filter(expression)], declared, route=route), route)
    assert result.outputs["t"]["z"].to_pylist() == [SECRETS[i] for i in rows]
    counts = result.quality_metrics["declared_casting"]["by_table"].get("t", {})
    assert counts.get("by_column", {}).get("k", {}).get("parse_null", 0) == emptied


@pytest.mark.parametrize(
    ("expression", "rows", "stored"), [("k >= 18", [0, 2], 0), ("k != 18", [0], 1)]
)
def test_quarantine_stores_the_row_that_is_left_once(
    expression: str, rows: list[int], stored: int, tmp_path: Path
) -> None:
    from tests.acceptance._f06_support import PROTECTED_QUARANTINE
    from tests.acceptance.test_f06_declared_casting import _local_runtime

    config = _config(tmp_path, BAD, [_filter(expression)])
    config["tables"][0]["columns"][0]["error_policy"] = "quarantine"
    config["protected_quarantine"] = PROTECTED_QUARANTINE
    result = run(config, "full_frame", quarantine_runtime=_local_runtime(tmp_path))
    assert result.outputs["t"]["z"].to_pylist() == [SECRETS[i] for i in rows]
    counts = result.quality_metrics["declared_casting"]["by_table"].get("t", {})
    assert counts.get("by_column", {}).get("k", {}).get("parse_quarantine", 0) == stored


# ---------------------------------------------------------------------------
# Parquet, and a `when:`, take the same comparison of a decimal and of a day.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", ["when", "filter"])
@pytest.mark.parametrize(
    ("condition", "rows"),
    [("k == 1.10", [0]), ("k != 1.1", [1, 2]), ("k in [1.10, 2]", [0]), ("not (k > 1)", [2])],
)
def test_a_parquet_decimal_equals_the_number_that_is_written(
    condition: str, rows: list[int], surface: str, tmp_path: Path
) -> None:
    cells = pa.array([Decimal("1.10"), Decimal("1.11"), None], pa.decimal128(10, 2))
    table = _table(cells)
    if surface == "when":
        config = job(tmp_path, "parquet", table, condition)
        out = run(config, "full_frame").outputs["t"]["z"].to_pylist()
        assert [i for i, value in enumerate(out) if value == "REDACTED"] == rows
        return
    config = job(tmp_path, "parquet", table, "", transforms=[_filter(condition)])
    config["tables"][0]["columns"][1].update(strategy="passthrough")
    run_config_only_checks(config, sources=facts(config))
    assert run(config, "full_frame").outputs["t"]["z"].to_pylist() == [SECRETS[i] for i in rows]


def test_a_filter_takes_a_quoted_day_on_a_parquet_date(tmp_path: Path) -> None:
    table = _table(pa.array([dt.date.fromisoformat(d) for d in DAYS], pa.date32()))
    config = job(tmp_path, "parquet", table, "", transforms=[_filter("k >= '2024-01-31'")])
    config["tables"][0]["columns"][1].update(strategy="passthrough")
    assert run(config, "full_frame").outputs["t"]["z"].to_pylist() == ["s1", "s2"]


@pytest.mark.parametrize("seed", range(60))
def test_a_declared_column_answers_as_the_loop_over_the_parsed_rows(seed: int) -> None:
    """The property test of the native types, on text that the config declares."""
    pick = random.Random(seed)
    text = {"i": ["7", "-3", "", "007", "12"], "d": ["1.10", "", "-2.00", "3.14", "1.1"]}
    text["day"] = ["2024-01-31", "2024-01-01", "", "2024-02-29", "2024-01-31"]
    parsed: dict[str, Any] = {"i": int, "d": Decimal, "day": dt.date.fromisoformat}
    literal = {"i": ["7", "-3", "12"], "d": ["1.10", "-2", "3.14"]}
    literal["day"] = ["'2024-01-31'", "'2024-02-29'"]
    blank = {"sentinel_to_null": {"id": "sentinel/exact/v1", "values": [""]}}
    columns = [
        {"name": n, "strategy": "passthrough", "error_policy": "fail", **spec, **blank}
        for n, spec in (("i", INT), ("d", MONEY), ("day", DAY))
    ]
    parts, tests = [], []
    for _ in range(2):
        name, sign = pick.choice(list(text)), pick.choice(["==", "!=", "<", ">=", "in", "not in"])
        chosen = pick.sample(literal[name], 2 if "in" in sign else 1)
        wanted = [parsed[name](one.strip("'")) for one in chosen]
        parts.append(f"{name} {sign} " + (f"[{', '.join(chosen)}]" if "in" in sign else chosen[0]))
        tests.append((name, sign, wanted))

    def holds(row: int, name: str, sign: str, wanted: list[Any]) -> bool:
        cell = text[name][row]
        if not cell:
            return sign in ("!=", "not in")
        value = parsed[name](cell)
        answers = {"==": value == wanted[0], "!=": value != wanted[0], "<": value < wanted[0]}
        answers |= {">=": value >= wanted[0], "in": value in wanted, "not in": value not in wanted}
        return bool(answers[sign])

    joined = pick.choice(["and", "or"])
    ops = [_filter(f"not ({parts[0]}) {joined} {parts[1]}")]
    config = {"version": 2, "tables": [{"name": "t", "columns": columns, "transforms": ops}]}
    kept = apply_table_transforms(config, "t", pa.table({**text, "row": list(range(5))}))
    answers = [(not holds(r, *tests[0]), holds(r, *tests[1])) for r in range(5)]
    want = [r for r, a in enumerate(answers) if (all(a) if joined == "and" else any(a))]
    assert kept["row"].to_pylist() == want, ops
