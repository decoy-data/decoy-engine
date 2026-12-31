"""The key check counted in parts gives the counts of the single query. All values are made up.

`ORPHAN_ROWS_PER_PART` is the module setting these tests turn down so small tables split.
"""

from __future__ import annotations

import datetime as dt
import decimal
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import parse_relationship_config
from decoy_engine.profiling import KeyBatches, KeyFacts, _scan_integrity, key_facts
from decoy_engine.verification.postmask import (
    check_keys,
    from_table,
    key_batches,
    keys_report,
)

PART_ROWS = "ORPHAN_ROWS_PER_PART"
ONE_QUERY = 1_000_000_000

Row = tuple[Any, ...]


def _batches(rows: list[Row], types: list[pa.DataType]) -> KeyBatches:
    names = [f"c{i}" for i in range(len(types))]
    table = pa.table(
        {
            n: pa.array([r[i] for r in rows], t)
            for i, (n, t) in enumerate(zip(names, types, strict=True))
        }
    )
    return key_batches(from_table("t", table), names)


def _plain_count(parent: list[Row], child: list[Row]) -> tuple[int, ...]:
    """The counts worked out in plain Python, with no database."""
    whole_parent = [r for r in parent if None not in r]
    whole_child = [r for r in child if None not in r]
    orphans = [r for r in whole_child if r not in set(whole_parent)]
    return (
        len(parent),
        len(parent) - len(whole_parent),
        len(whole_parent) - len(set(whole_parent)),
        len(child),
        len(child) - len(whole_child),
        len(orphans),
        len(set(orphans)),
    )


def _flat(facts: KeyFacts) -> tuple[int, ...]:
    c = facts.children[0]
    return (
        facts.parent_rows,
        facts.parent_null_key_rows,
        facts.parent_duplicate_excess,
        c.rows,
        c.null_key_rows,
        c.orphan_rows,
        c.orphan_distinct_keys,
    )


def _count(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    part_rows: int,
    parent: KeyBatches,
    child: KeyBatches,
) -> KeyFacts:
    monkeypatch.setattr(_scan_integrity, PART_ROWS, part_rows, raising=False)
    scratch = tmp_path / f"s{part_rows}"
    return key_facts(parent, [child], scratch=scratch, memory_limit="256MB")


S, I32, I64, D = pa.string(), pa.int32(), pa.int64(), pa.date32()
DAY = dt.date(2020, 1, 1)


def _days(*offsets: int) -> list[Row]:
    return [(DAY + dt.timedelta(days=o),) for o in offsets]


def _text(*values: str | None) -> list[Row]:
    return [(v,) for v in values]


# name, parent rows, parent types, child rows, child types
CASES: list[tuple[str, list[Row], list[pa.DataType], list[Row], list[pa.DataType]]] = [
    (
        "real-orphans",
        _text(*(f"P{i}" for i in range(40))),
        [S],
        _text(*(f"P{i % 40}" for i in range(200)), "X1", "X1", "X2", "X3"),
        [S],
    ),
    (
        "duplicate-parents",
        _text("a", "a", "a", "b", "b", "c", "d", "e"),
        [S],
        _text("a", "b", "c", "z"),
        [S],
    ),
    (
        "null-keys",
        _text("a", None, None, "b", "c"),
        [S],
        _text(None, "a", None, "q", "b", None),
        [S],
    ),
    (
        "composite-one-null-part",
        [("1", "a"), ("2", "a"), ("2", "a"), (None, "a"), ("4", None), ("5", "b")],
        [S, S],
        [("1", "a"), ("2", "b"), ("9", "a"), (None, "a"), ("9", None), ("5", "b"), ("9", "a")],
        [S, S],
    ),
    (
        "whole-numbers",
        [(i,) for i in range(30)],
        [I64],
        [(i % 35,) for i in range(140)] + [(None,), (-1,)],
        [I32],
    ),
    ("dates", _days(*range(20)), [D], _days(0, 0, 5, 19, 20, 21, 21, 400), [D]),
    (
        "case-and-spaces",
        _text("Ann", "ann", " ann", "ann ", "BOB"),
        [S],
        _text("Ann", "ANN", "ann", " ann", "ann  ", "bob", "BOB", "Bob "),
        [S],
    ),
    (
        "one-frequent-key",
        _text(*(f"k{i}" for i in range(10))),
        [S],
        _text(*(["k3"] * 500), *(["nobody"] * 500), "k1"),
        [S],
    ),
    (
        "review-composite",
        [(1, "A"), (1, "A"), (2, None)],
        [I64, S],
        [(1, "A"), (9, "Z"), (9, "Z"), (1, None), (None, "A")],
        [I32, pa.dictionary(pa.int32(), pa.string())],
    ),
    (
        "signed-zero",
        [(0.0,), (1.5,)],
        [pa.float64()],
        [(-0.0,), (0.0,), (1.5,), (-0.0,), (2.5,), (float("nan"),), (None,)],
        [pa.float64()],
    ),
    (
        "mixed-type-tokens",
        _text(*(str(i) for i in range(20))),
        [S],
        [(i % 25,) for i in range(100)],
        [I64],
    ),
    (
        "repeated-orphan-everywhere",
        _text(*(f"P{i}" for i in range(30))),
        [S],
        _text(*[v for i in range(60) for v in (f"P{i % 30}", "gone", f"new{i % 7}")]),
        [S],
    ),
    (
        "decimals",
        [(decimal.Decimal(i) / 100,) for i in range(30)],
        [pa.decimal128(12, 2)],
        [(decimal.Decimal(i % 37) / 100,) for i in range(90)] + [(None,)],
        [pa.decimal128(12, 2)],
    ),
    ("empty-child", _text("a", "b", "c"), [S], [], [S]),
    ("empty-parent", [], [S], _text("a", "a", "b", None), [S]),
    ("both-empty", [], [S], [], [S]),
]


@pytest.mark.parametrize(
    ("parent", "parent_types", "child", "child_types"),
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_counts_in_parts_equal_the_single_query(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parent: list[Row],
    parent_types: list[pa.DataType],
    child: list[Row],
    child_types: list[pa.DataType],
) -> None:
    keys = _batches(parent, parent_types), _batches(child, child_types)
    whole = _count(tmp_path, monkeypatch, ONE_QUERY, *keys)
    parts = _count(tmp_path, monkeypatch, 2, *keys)

    assert whole.status == parts.status == "checked"
    if parent_types == child_types:
        nan_free = [tuple(None if v != v else v for v in r) for r in child]
        assert _flat(whole) == _plain_count(parent, nan_free)
    assert _flat(parts) == _flat(whole)


def test_the_review_example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = next(c for c in CASES if c[0] == "review-composite")
    keys = _batches(case[1], case[2]), _batches(case[3], case[4])
    for part_rows in (ONE_QUERY, 1):
        facts = _count(tmp_path, monkeypatch, part_rows, *keys)
        # one duplicate, one null parent, two null children, two orphan rows, one orphan key
        assert _flat(facts) == (3, 1, 1, 5, 2, 2, 1)


def test_whole_floats_against_integers_count_the_same_in_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = (
        _batches([(i,) for i in range(20)], [I64]),
        _batches([(float(i % 25),) for i in range(90)], [pa.float64()]),
    )
    whole = _count(tmp_path, monkeypatch, ONE_QUERY, *keys)
    parts = _count(tmp_path, monkeypatch, 2, *keys)

    assert parts == whole


def _orphan_statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    real = _scan_integrity.scratch_native
    seen: list[str] = []

    def native(call: Callable[..., Any], *args: Any) -> Any:
        if args and isinstance(args[0], str) and "NOT EXISTS" in args[0]:
            seen.append(args[0])
        return real(call, *args)

    monkeypatch.setattr(_scan_integrity, "scratch_native", native)
    return seen


@pytest.mark.parametrize(("part_rows", "statements"), [(ONE_QUERY, 2), (80, 2), (20, 8), (7, 24)])
def test_the_part_size_decides_how_often_the_orphans_are_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part_rows: int, statements: int
) -> None:
    seen = _orphan_statements(monkeypatch)
    keys = (
        _batches(_text(*(f"P{i}" for i in range(20))), [S]),
        _batches(_text(*(f"P{i % 25}" for i in range(80))), [S]),
    )
    facts = _count(tmp_path, monkeypatch, part_rows, *keys)

    assert len(seen) == statements  # rows and distinct keys, once per part
    assert _flat(facts)[5:] == (15, 5)


def test_a_child_of_several_parents_counts_the_same_in_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = {"a": [f"A{i}" for i in range(12)], "b": [f"B{i}" for i in range(12)]}
    child = [*ids["a"], *ids["b"], "gone", "gone", "A1", None] * 3
    frames = {
        "a": from_table("a", pa.table({"id": pa.array(ids["a"], S)})),
        "b": from_table("b", pa.table({"id": pa.array(ids["b"], S)})),
        "c": from_table("c", pa.table({"pid": pa.array(child, S)})),
    }
    rels = [
        parse_relationship_config(
            {
                "parent": {"table": p, "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "warn",
            },
            prefix="relationship is invalid",
        )
        for p in ("a", "b")
    ]
    results = []
    for part_rows in (ONE_QUERY, 3):
        monkeypatch.setattr(_scan_integrity, PART_ROWS, part_rows)
        keys = check_keys(
            rels, frames, frames, scratch=tmp_path / str(part_rows), memory_limit="128MB"
        )
        results.append(keys_report(keys))

    assert results[0] == results[1]
    foreign = next(k for k in results[0] if k["table"] == "c")
    assert foreign["output"]["orphan_rows"] == 6 and foreign["output"]["orphan_distinct_keys"] == 1
