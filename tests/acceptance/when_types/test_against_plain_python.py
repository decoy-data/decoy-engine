"""`when:` and `filter` against a plain Python loop over the rows.

Every condition is built twice: as text for the engine, and as a function of one row. The rows come
through the conversion each surface uses, in one piece, row by row, and in a piece that holds only
blanks. The column names are those that an evaluator could make up for itself.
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

from decoy_engine.config import DeriveOp, FilterOp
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
_TRUTH = {"True": True, "False": False}
COLUMNS: dict[str, tuple[pa.Array, dict[str, Any]]] = {
    "_q0": (pa.array(WORDS), _TEXTS),
    "_t0": (pa.array(MARKS), _TEXTS),
    "account": (_coded(WORDS, pa.string()), _TEXTS),
    "last name": (pa.array(MARKS, pa.large_string()), _TEXTS),
    "_v0": (pa.array([7, -3, 9, 0, 2]), _NUMBERS),
    "_v2": (pa.array([None, 7, 9, 0, 2]), _NUMBERS),
    "_w0": (pa.array([7.0, None, 2.5, -3.0, 9.0]), _NUMBERS),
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
    if joins and pick.random() < 0.25:
        left, right = pick.sample(["_q0", "_t0", "account", "last name"], 2)
        read = [f"{{{left}}}", f"{{{right}}}"]
        text, value = " + ".join(read), lambda row: _join(row[left], row[right])
        fits: dict[str, Any] = {repr(v): v for v in ("accountx", "77", "b", "_v0ount")}
    else:
        # A `when:` reserves the name of a function.
        name = pick.choice([one for one in COLUMNS if joins or one != "abs"])
        text, value, fits = f"{{{name}}}", lambda row: row[name], COLUMNS[name][1]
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
    """The dates and times as Arrow-backed columns, the rest as every run reads it."""

    def dtype_of(kind: pa.DataType) -> Any:
        return pd.ArrowDtype(kind) if pa.types.is_timestamp(kind) else None

    return pd.DataFrame(piece.to_pandas(types_mapper=dtype_of))


@pytest.mark.parametrize("seed", range(150))
@pytest.mark.parametrize("frame_of", [lambda t: to_pandas_fk_safe(t, ()), _arrow_backed])
def test_a_when_selects_the_rows_of_the_loop(frame_of: Any, seed: int) -> None:
    text, test = _condition(random.Random(seed), joins=False)
    condition = _named(text)
    for piece, rows in PIECES:
        mask = _eval_predicate(frame_of(piece), condition, "redact", column="z")
        got = mask.to_numpy(dtype=bool, na_value=False).tolist()
        assert got == [test(row) for row in rows], condition


@pytest.mark.parametrize("seed", range(150))
@pytest.mark.parametrize("frame_of", [to_transform_frame, _arrow_backed])
def test_a_filter_keeps_the_rows_of_the_loop(frame_of: Any, seed: int) -> None:
    text, test = _condition(random.Random(seed), joins=True)
    condition = _named(text)
    for piece, rows in PIECES:
        kept = apply_transform(frame_of(piece), FilterOp(op="filter", expression=condition))
        assert kept.index.tolist() == [i for i, row in enumerate(rows) if test(row)], condition


JOINS: dict[str, Callable[[Row], Any]] = {
    "'acc' + 'ount'": lambda row: "account",
    "_q0 + _t0": lambda row: _join(row["_q0"], row["_t0"]),
    "`last name` + _q0": lambda row: _join(row["last name"], row["_q0"]),
    "account + ' ' + `last name`": lambda row: _join(_join(row["account"], " "), row["last name"]),
}


@pytest.mark.parametrize("frame_of", [to_transform_frame, _arrow_backed])
@pytest.mark.parametrize("expression", JOINS)
def test_a_derive_joins_the_text_of_the_row(expression: str, frame_of: Any) -> None:
    for piece, rows in PIECES:
        op = DeriveOp(op="derive", column="made", expression=expression)
        made = apply_transform(frame_of(piece), op)["made"]
        got = [None if v is None or v is pd.NA or v is np.nan else v for v in made.tolist()]
        assert got == [JOINS[expression](row) for row in rows]
