"""`when:` and `filter` against a plain Python loop over the rows.

Every condition is built twice: as text for the engine, and as a function of one row. The rows come
through the conversion each surface uses, in one piece, row by row, and in a piece that holds only
blanks. The column names are those that an evaluator could make up for itself. A 32-bit
float column compares at its own precision, so the loop rounds the literal first.
"""

from __future__ import annotations

import datetime as dt
import operator
import random
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import apply_table_transforms
from decoy_engine.config import DeriveOp, FilterOp
from decoy_engine.execution import _transforms, _when_gate
from decoy_engine.execution._fk_keys import to_pandas_fk_safe
from decoy_engine.execution._transforms import apply_transform
from decoy_engine.execution._transforms_table import to_transform_frame
from decoy_engine.execution._when_gate import _eval_predicate

Row = dict[str, Any]
Test = Callable[[Row], bool]
UTC = dt.timezone.utc
FAR = dt.datetime(9999, 12, 31)
MOMENTS = [dt.datetime(2024, 1, 2), dt.datetime(2024, 1, 1), None, FAR, dt.datetime(2024, 1, 1, 5)]
ZONED = [None if m is None else m.replace(tzinfo=UTC) for m in MOMENTS]
WORDS = ["account", None, "7", "b", "_v0"]
MARKS = ["x", "7", None, "", "ount"]
NAMED = {
    "2024-01-01": dt.datetime(2024, 1, 1),
    "2024-01-01 05:00:00": dt.datetime(2024, 1, 1, 5),
    "2024-01-01 00:00:00.0001": dt.datetime(2024, 1, 1, microsecond=100),
    "9999-12-31": FAR,
    "Jan 2 2024": dt.datetime(2024, 1, 2),
}


def _coded(values: list[Any], kind: pa.DataType) -> pa.Array:
    """A dictionary whose order is not that of the values."""
    distinct = [v for v in values if v is not None]
    codes = pa.array([None if v is None else distinct.index(v) for v in values], pa.int32())
    return pa.DictionaryArray.from_arrays(codes, pa.array(distinct, kind), ordered=True)


# Each column, with the literals that fit it: the text of the literal and its value.
_TEXTS = {repr(v): v for v in ("account", "7", "b", "_v0", "x", "acc", "")}
_NUMBERS = {"7": 7, "-3": -3, "2.5": 2.5, "9": 9, "0": 0}
_NAIVE = {repr(text): value for text, value in NAMED.items()}
_AWARE = {repr(f"{v}+00:00"): v.replace(tzinfo=UTC) for v in NAMED.values()}
RATES = [0.1, None, 0.25, 1.1, -3.0]
# The number that a 32-bit float holds for each literal.
_NARROW = {text: float(np.float32(text)) for text in ("0.1", "0.25", "1.1", "-3", "0.3")}
_TRUTH = {"True": True, "False": False}
COLUMNS: dict[str, tuple[pa.Array, dict[str, Any]]] = {
    "_q0": (pa.array(WORDS), _TEXTS),
    "_t0": (pa.array(MARKS), _TEXTS),
    "account": (_coded(WORDS, pa.string()), _TEXTS),
    "last name": (pa.array(MARKS, pa.large_string()), _TEXTS),
    "_v0": (pa.array([7, -3, 9, 0, 2]), _NUMBERS),
    "_v2": (pa.array([None, 7, 9, 0, 2]), _NUMBERS),
    "_w0": (pa.array([7.0, None, 2.5, -3.0, 9.0]), _NUMBERS),
    "rate": (pa.array(RATES, pa.float32()), _NARROW),
    "_d0": (pa.array([True, None, False, True, False]), _TRUTH),
    "abs": (pa.array(MOMENTS, pa.timestamp("ms")), _NAIVE),
    "_v1": (pa.array(MOMENTS, pa.timestamp("us")), _NAIVE),
    "_v": (_coded(MOMENTS, pa.timestamp("us")), _NAIVE),
    "seen": (pa.array(ZONED, pa.timestamp("ms", tz="UTC")), _AWARE),
}
TABLE = pa.table({name: array for name, (array, _) in COLUMNS.items()})
ROWS: list[Row] = TABLE.to_pylist()
SIGNS = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


def _leaf(pick: random.Random, joins: bool) -> tuple[str, Test]:
    """One comparison. `{name}` stands for the column, which the two surfaces quote differently. A
    blank row is selected by `!=` and `not in` alone."""
    fits: dict[str, Any]
    if joins and pick.random() < 0.05:
        text, value = "{rate} * 2", lambda row: _twice(row["rate"])
        fits = {"0.5": 0.5, "-6": -6, "0.3": 0.3}  # the same answer at 32 and at 64 bits
    elif joins and pick.random() < 0.1:
        name = pick.choice(["_v0", "_v2", "_w0"])
        text, value = f"{{{name}}} * 2", lambda row: _twice(row[name])
        fits = {"14": 14, "-6": -6, "5.0": 5.0, "18": 18}
    elif joins and pick.random() < 0.25:
        left, right = pick.sample(["_q0", "_t0", "account", "last name"], 2)
        read = [f"{{{left}}}", f"{{{right}}}"]
        text, value = " + ".join(read), lambda row: _join(row[left], row[right])
        fits = {repr(v): v for v in ("accountx", "77", "b", "_v0ount")}
    else:
        # A `when:` reserves the name of a function.
        name = pick.choice([one for one in COLUMNS if joins or one != "abs"])
        text, value, fits = f"{{{name}}}", lambda row: row[name], COLUMNS[name][1]
    if joins and pick.random() < 0.15:  # a list beside == or != means membership, on either side
        chosen, equal = pick.sample(list(fits), pick.randint(1, 2)), pick.random() < 0.5
        wanted = [fits[one] for one in chosen]
        sides = [text, f"[{', '.join(chosen)}]"]
        pick.shuffle(sides)
        return (
            f" {'==' if equal else '!='} ".join(sides),
            lambda row: (value(row) is not None and value(row) in wanted) == equal,
        )
    if pick.random() < 0.35:
        chosen, negated = pick.sample(list(fits), pick.randint(1, 2)), pick.random() < 0.5
        wanted = [fits[one] for one in chosen]
        return (
            f"{text} {'not in' if negated else 'in'} [{', '.join(chosen)}]",
            lambda row: (value(row) is not None and value(row) in wanted) != negated,
        )
    sign, literal = pick.choice(list(SIGNS)), pick.choice(list(fits))
    flipped = pick.random() < 0.3

    def holds(row: Row) -> bool:
        if value(row) is None:
            return sign == "!="
        sides = (fits[literal], value(row)) if flipped else (value(row), fits[literal])
        return bool(SIGNS[sign](*sides))

    return f"{literal} {sign} {text}" if flipped else f"{text} {sign} {literal}", holds


def _twice(value: float | None) -> float | None:
    return None if value is None else value * 2


def _join(left: str | None, right: str | None) -> str | None:
    return None if left is None or right is None else left + right


def _condition(pick: random.Random, joins: bool, depth: int = 2) -> tuple[str, Test]:
    shape = pick.random() if depth else 1.0
    if shape < 0.25:
        text, test = _condition(pick, joins, depth - 1)
        return f"not ({text})", lambda row: not test(row)
    if shape < 0.7:
        (a, first), (b, second) = (_condition(pick, joins, depth - 1) for _ in range(2))
        if pick.random() < 0.5:
            return f"({a}) and ({b})", lambda row: first(row) and second(row)
        return f"({a}) or ({b})", lambda row: first(row) or second(row)
    return _leaf(pick, joins)


def _named(text: str) -> str:
    for name in COLUMNS:
        text = text.replace(f"{{{name}}}", f"`{name}`" if name in ("last name", "abs") else name)
    return text


def _pieces() -> list[tuple[pa.Table, list[Row]]]:
    blank = pa.table({f.name: pa.nulls(2, f.type) for f in TABLE.schema})
    cuts = [TABLE, blank, TABLE.slice(0, 0), *(TABLE.slice(i, 1) for i in range(len(ROWS)))]
    return [(cut, cut.to_pylist()) for cut in cuts]


PIECES = _pieces()


def _arrow_backed(piece: pa.Table) -> pd.DataFrame:
    return pd.DataFrame(piece.to_pandas(types_mapper=pd.ArrowDtype))


def _pandas_nullable(piece: pa.Table) -> pd.DataFrame:
    """The types a Parquet file written by pandas brings back."""
    types = {
        pa.int64(): pd.Int64Dtype(),
        pa.float64(): pd.Float64Dtype(),
        pa.bool_(): pd.BooleanDtype(),
        pa.string(): pd.StringDtype("python"),
        pa.large_string(): pd.StringDtype("pyarrow"),
    }
    return pd.DataFrame(piece.to_pandas(types_mapper=types.get))


NULLABLE = {"arrow": _arrow_backed, "pandas nullable": _pandas_nullable}


@pytest.mark.parametrize("seed", range(150))
@pytest.mark.parametrize("frame_of", [lambda t: to_pandas_fk_safe(t, ()), *NULLABLE.values()])
def test_a_when_selects_the_rows_of_the_loop(frame_of: Any, seed: int) -> None:
    text, test = _condition(random.Random(seed), joins=False)
    condition = _named(text)
    for piece, rows in PIECES:
        mask = _eval_predicate(frame_of(piece), condition, "redact", column="z")
        got = mask.to_numpy(dtype=bool, na_value=False).tolist()
        assert got == [test(row) for row in rows], condition


@pytest.mark.parametrize("seed", range(150))
@pytest.mark.parametrize("frame_of", [to_transform_frame, *NULLABLE.values()])
def test_a_filter_keeps_the_rows_of_the_loop(frame_of: Any, seed: int) -> None:
    text, test = _condition(random.Random(seed), joins=True)
    condition = _named(text)
    for piece, rows in PIECES:
        kept = apply_transform(frame_of(piece), FilterOp(op="filter", expression=condition))
        assert kept.index.tolist() == [i for i, row in enumerate(rows) if test(row)], condition


@pytest.mark.parametrize("seed", range(150))
@pytest.mark.parametrize("frame_of", [to_transform_frame, *NULLABLE.values()])
def test_a_derive_gives_the_answers_of_the_loop(frame_of: Any, seed: int) -> None:
    text, test = _condition(random.Random(seed), joins=True)
    condition = _named(text)
    op = DeriveOp(op="derive", column="made", expression=condition)
    for piece, rows in PIECES:
        made = apply_transform(frame_of(piece), op)["made"]
        assert made.tolist() == [test(row) for row in rows], condition


JOINS: dict[str, Callable[[Row], Any]] = {
    "'acc' + 'ount'": lambda row: "account",
    "_q0 + _t0": lambda row: _join(row["_q0"], row["_t0"]),
    "`last name` + _q0": lambda row: _join(row["last name"], row["_q0"]),
    "account + ' ' + `last name`": lambda row: _join(_join(row["account"], " "), row["last name"]),
}


@pytest.mark.parametrize("frame_of", [to_transform_frame, *NULLABLE.values()])
@pytest.mark.parametrize("expression", JOINS)
def test_a_derive_joins_the_text_of_the_row(expression: str, frame_of: Any) -> None:
    for piece, rows in PIECES:
        op = DeriveOp(op="derive", column="made", expression=expression)
        made = apply_transform(frame_of(piece), op)["made"]
        got = [None if v is None or v is pd.NA or v is np.nan else v for v in made.tolist()]
        assert got == [JOINS[expression](row) for row in rows]


LISTED = [{"name": "z", "strategy": "passthrough"}]
MISFITS = {
    "text": ["7", "True", "[7]", "['7', 7]", "[None]", "[3 + 4]"],
    "number": ["'7'", "['7']", "[7, '7']", "[None]"],
    "truth": ["'True'", "['x']"],
    "moment": ["7", "'x'", "['2024-01-01', 7]", "'now'"],
}


@pytest.mark.parametrize("op", ["filter", "derive"])
@pytest.mark.parametrize("name", COLUMNS)
def test_a_literal_that_does_not_fit_is_refused_also_without_a_value(name: str, op: str) -> None:
    """The source knows the type of a column that holds no value in this piece."""
    fits = COLUMNS[name][1]
    kinds = {id(_TEXTS): "text", id(_NUMBERS): "number", id(_NARROW): "number", id(_TRUTH): "truth"}
    kind = kinds.get(id(fits), "moment")
    operands = [f"`{name}`"]
    operands += {"text": [f"`{name}` + 'x'"], "number": [f"`{name}` * 2"]}.get(kind, [])
    for operand in operands:
        for literal in MISFITS[kind]:
            sign = "in" if literal.startswith("[") else "=="
            step: dict[str, Any] = {"op": op, "expression": f"{operand} {sign} {literal}"}
            if op == "derive":
                step["column"] = "made"
            config = {
                "version": 2,
                "tables": [{"name": "t", "columns": LISTED, "transforms": [step]}],
            }
            for piece, _rows in PIECES[:3]:
                with pytest.raises(_transforms.TransformError) as caught:
                    apply_table_transforms(config, "t", piece)
                assert caught.value.code == "expression_literal_type_mismatch", step


def test_a_known_type_follows_the_transforms() -> None:
    blank = pa.table({"n": pa.nulls(2, pa.float64()), "s": pa.nulls(2, pa.string())})

    def made(*ops: tuple[str, str]) -> list[Any]:
        steps = [{"op": "derive", "column": name, "expression": text} for name, text in ops]
        config = {"version": 2, "tables": [{"name": "t", "columns": LISTED, "transforms": steps}]}
        return list(apply_table_transforms(config, "t", blank)["last"].to_pylist())

    assert made(("m", "n * 2"), ("last", "m > 3")) == [False, False]
    assert made(("m", "s + 'x'"), ("last", "m != 'x'")) == [True, True]
    for wrong in ((("m", "n * 2"), ("last", "m == '3'")), (("m", "s + 'x'"), ("last", "m == 3"))):
        with pytest.raises(_transforms.TransformError):
            made(*wrong)


# One column of each nullable type, with its blanks, and a test that is false for no blank row.
KINDS: dict[str, tuple[Any, str, str]] = {
    "boolean": (pd.array([True, None, False], dtype="boolean"), "k == True", "k != True"),
    "Int64": (pd.array([7, None, 3], dtype="Int64"), "k > 5", "k != 7"),
    "UInt8": (pd.array([7, None, 3], dtype="UInt8"), "k > 5", "k != 7"),
    "Float64": (pd.array([7.5, None, 3.0], dtype="Float64"), "k > 5", "k != 7.5"),
    "string": (pd.array(["x", None, "b"], dtype="string[python]"), "k > 'm'", "k != 'x'"),
    "string pyarrow": (pd.array(["x", None, "b"], dtype="string[pyarrow]"), "k > 'm'", "k != 'x'"),
    "arrow bool": (
        pd.array([True, None, False], dtype=pd.ArrowDtype(pa.bool_())),
        "k == True",
        "k != True",
    ),
    "arrow int": (pd.array([7, None, 3], dtype=pd.ArrowDtype(pa.int32())), "k > 5", "k != 7"),
    "arrow float": (
        pd.array([7.5, None, 3], dtype=pd.ArrowDtype(pa.float32())),
        "k > 5",
        "k != 7.5",
    ),
    "arrow text": (
        pd.array(["x", None, "b"], dtype=pd.ArrowDtype(pa.string())),
        "k > 'm'",
        "k != 'x'",
    ),
}


@pytest.mark.parametrize("surface", ["when", "filter"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_blank_of_a_nullable_type_gets_an_answer(kind: str, surface: str) -> None:
    values, true_for_first, differs = KINDS[kind]
    blank = values[1:2]
    for condition, rows in {
        true_for_first: [True, False, False],
        f"not ({true_for_first})": [False, True, True],
        differs: [False, True, True],
        f"not ({differs})": [True, False, False],
    }.items():
        for cells, want in ((values, rows), (blank, rows[1:2]), (values[:0], [])):
            assert _answer(pd.DataFrame({"k": cells}), condition, surface) == want, condition


def _answer(frame: pd.DataFrame, condition: str, surface: str) -> list[bool]:
    if surface == "when":
        return list(_eval_predicate(frame, condition, "redact", column="z").tolist())
    kept = apply_transform(frame, FilterOp(op="filter", expression=condition)).index
    return [i in kept for i in frame.index]


@pytest.mark.parametrize(
    ("expression", "rows"),
    [
        ("ok", [0]),
        ("not ok", [1, 2]),
        ("~ok", [1, 2]),
        ("ok or n > 5", [0]),
        ("(ok or n > 5) == False", [1, 2]),
        ("n != m", [1, 2]),
        ("n == m", [0]),
        ("not (n == m)", [1, 2]),
        ("n * 2 != 14", [1, 2]),
        ("not (abs(n) > 5)", [1, 2]),
    ],
)
@pytest.mark.parametrize("backend", ["numpy_nullable", "pyarrow"])
def test_every_form_of_a_filter_gives_a_blank_an_answer(
    expression: str, rows: list[int], backend: Any
) -> None:
    frame = pd.DataFrame(
        {
            "ok": pd.array([True, None, False], dtype="boolean"),
            "n": pd.array([7, None, 3], dtype="Int64"),
            "m": pd.array([7, 1, None], dtype="Int64"),
        }
    ).convert_dtypes(dtype_backend=backend)
    kept = apply_transform(frame, FilterOp(op="filter", expression=expression))
    assert kept.index.tolist() == rows


@pytest.mark.parametrize("dtype", ["bool", "boolean"])
@pytest.mark.parametrize(
    ("expression", "rows"),
    [
        ("flag.sort_values()", [0]),
        ("not flag.sort_values()", [1, 2]),
        ("flag.sort_values() and n > 0", [0]),
        ("flag.sort_values() == True", [0]),
    ],
)
def test_the_answers_belong_to_their_rows(expression: str, rows: list[int], dtype: Any) -> None:
    flags = pd.array([True, False, False], dtype=dtype)
    frame = pd.DataFrame({"flag": flags, "n": [1, 2, 3]}, index=[0, 1, 2])
    kept = apply_transform(frame, FilterOp(op="filter", expression=expression))
    assert kept.index.tolist() == rows


@pytest.mark.parametrize("dtype", ["bool", "boolean"])
@pytest.mark.parametrize("expression", ["flag.head(1)", "not flag.head(1)", "flag.head(1) or flag"])
def test_an_answer_for_some_rows_only_is_refused(expression: str, dtype: Any) -> None:
    frame = pd.DataFrame({"flag": pd.array([True, False, False], dtype=dtype)})
    with pytest.raises(_transforms.TransformError):
        apply_transform(frame, FilterOp(op="filter", expression=expression))


def test_a_32_bit_float_compares_at_its_own_precision() -> None:
    frame = pd.DataFrame({"rate": np.array([0.1, 0.2], dtype="float32")})
    for surface in ("when", "filter"):
        assert _answer(frame, "rate == 0.1", surface) == [True, False]
        assert _answer(frame, "rate in [0.1, 0.3]", surface) == [True, False]
        assert _answer(frame, "rate not in [0.1]", surface) == [False, True]
    assert _answer(frame, "rate in [0.05 + 0.05, 7]", "filter") == [True, False]
    assert _answer(frame, "rate * 2 in [-(0.1 - 0.3)]", "filter") == [True, False]


@pytest.mark.parametrize("surface", ["when", "filter"])
def test_a_row_without_an_answer_stops_the_run(surface: str, monkeypatch: Any) -> None:
    """The guard behind the rule: a missing answer never counts as a no."""
    hole = pd.Series(pd.array([True, None, False], dtype="boolean"))
    module, name = {
        "when": (_when_gate, "_pandas_eval"),
        "filter": (_transforms, "_eval_guarded"),
    }[surface]
    monkeypatch.setattr(module, name, lambda *_a, **_k: hole)
    frame = pd.DataFrame({"k": ["secret-a", "secret-b", None]})
    with pytest.raises(Exception) as caught:
        _answer(frame, "k == 'secret-a'", surface)
    assert str(getattr(caught.value, "code", "")).endswith("expression_not_boolean")
    assert "secret" not in str(caught.value)
    assert caught.value.column == ("z" if surface == "when" else "k")
