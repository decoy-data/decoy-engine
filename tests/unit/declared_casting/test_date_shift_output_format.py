"""A declared date with an `output_format` is shifted as a date and rendered once, on every route.

The declared parse format is how the cell is read, the `output_format` how it is written. All
values are made up.
"""

from __future__ import annotations

import copy
import pickle
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.plan import PlanCompileError
from tests.acceptance._f06_support import column, config, run, text_table, write_csv
from tests.native._declared_casting_support import (
    ONE_TABLE,
    PRESERVED,
    READ,
    REPEATS,
    SHIFTED,
    WRITE,
    date_column,
    one_table,
    rows,
)
from tests.unit.execution._r3_scenarios import without_companion


def _linked(tmp_path: Path, preserve: bool, **kwargs: Any) -> Any:
    ids, cells = rows()
    parent = write_csv(tmp_path / "p.csv", ["id"], [[i] for i in ids])
    child = write_csv(
        tmp_path / "c.csv", ["pid", "seen"], [list(r) for r in zip(ids, cells, strict=True)]
    )
    raw = config(
        [column("id", "hash", namespace="ids")],
        source_path=parent,
        table="p",
    )
    raw["sources"]["c"] = {"type": "file", "format": "csv", "has_header": True, "path": child}
    raw["targets"]["c"] = {"type": "file", "format": "csv", "path": child + ".out"}
    raw["tables"].append(
        {
            "name": "c",
            "columns": [column("pid", "hash", namespace="ids"), date_column(preserve=preserve)],
        }
    )
    raw["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["id"]},
            "children": [{"table": "c", "columns": ["pid"]}],
            "orphan_policy": "preserve",
            "namespace": "ids",
        }
    ]
    return run(raw, {"p": text_table(id=ids), "c": text_table(pid=ids, seen=cells)}, **kwargs)


_LINKED = {
    "auto": {},
    "full_frame": {"execution_mode": "full_frame"},
    "sequential": {"execution_mode": "sequential"},
    "small_budget": {"out_of_core_budget_bytes": 64 << 20, "out_of_core_threshold_rows": 1},
}


def _check(result: Any, table: str, preserve: bool) -> None:
    expected = PRESERVED if preserve else SHIFTED
    assert result.outputs[table].column("seen").to_pylist() == expected * REPEATS


@contextmanager
def _companion(state: str) -> Iterator[None]:
    if state == "absent":
        with without_companion():
            yield
    else:
        yield


@pytest.mark.parametrize("preserve", [False, True], ids=["shifted", "preserved"])
@pytest.mark.parametrize("companion", ["installed", "absent"])
@pytest.mark.parametrize("lane", list(ONE_TABLE))
def test_one_table(tmp_path: Path, lane: str, companion: str, preserve: bool) -> None:
    with _companion(companion):
        _check(one_table(tmp_path, preserve, **ONE_TABLE[lane]), "t", preserve)


@pytest.mark.parametrize("preserve", [False, True], ids=["shifted", "preserved"])
@pytest.mark.parametrize("companion", ["installed", "absent"])
@pytest.mark.parametrize("lane", list(_LINKED))
def test_linked_tables(tmp_path: Path, lane: str, companion: str, preserve: bool) -> None:
    with _companion(companion):
        _check(_linked(tmp_path, preserve, **_LINKED[lane]), "c", preserve)


def test_without_an_output_format_the_text_output_is_unchanged(tmp_path: Path) -> None:
    ids, cells = rows()
    path = write_csv(
        tmp_path / "t.csv", ["id", "seen"], [list(r) for r in zip(ids, cells, strict=True)]
    )
    raw = config([column("id"), date_column(None)], source_path=path, table="t")
    result = run(raw, {"t": text_table(id=ids, seen=cells)})
    got = result.outputs["t"].column("seen").to_pylist()
    assert got == ["2026-02-01", "2026-04-04", None, None] * REPEATS


_PEOPLE = 20
_VISITS = 5


@pytest.mark.parametrize("companion", ["installed", "absent"])
@pytest.mark.parametrize("lane", list(_LINKED))
def test_each_person_is_shifted_the_same_on_both_tables(
    tmp_path: Path, lane: str, companion: str
) -> None:
    people = [f"P{i:05d}" for i in range(_PEOPLE)]
    born = [f"{1 + i:02d}/03/2026" for i in range(_PEOPLE)]
    visitors = people * _VISITS
    seen = [f"{1 + (i + v) % 28:02d}/06/2026" for v in range(_VISITS) for i in range(_PEOPLE)]
    window = {"min_days": -30, "max_days": 30, "group_by": "who"}

    def date(name: str) -> dict[str, Any]:
        spec = date_column()
        return {**spec, "name": name, "provider_config": window}

    parent = write_csv(
        tmp_path / "p.csv", ["who", "born"], [list(r) for r in zip(people, born, strict=True)]
    )
    child = write_csv(
        tmp_path / "c.csv", ["who", "seen"], [list(r) for r in zip(visitors, seen, strict=True)]
    )
    raw = config(
        [column("who", "hash", namespace="ids"), date("born")], source_path=parent, table="p"
    )
    raw["sources"]["c"] = {"type": "file", "format": "csv", "has_header": True, "path": child}
    raw["targets"]["c"] = {"type": "file", "format": "csv", "path": child + ".out"}
    raw["tables"].append(
        {"name": "c", "columns": [column("who", "hash", namespace="ids"), date("seen")]}
    )
    raw["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["who"]},
            "children": [{"table": "c", "columns": ["who"]}],
            "orphan_policy": "preserve",
            "namespace": "ids",
        }
    ]
    sources = {"p": text_table(who=people, born=born), "c": text_table(who=visitors, seen=seen)}
    with _companion(companion):
        result = run(raw, sources, **_LINKED[lane])

    shifts: dict[str, set[int]] = {p: set() for p in people}
    for table, ids, before, name in (("p", people, born, "born"), ("c", visitors, seen, "seen")):
        after = result.outputs[table].column(name).to_pylist()
        for who, old, new in zip(ids, before, after, strict=True):
            days = datetime.strptime(new, "%m/%d/%Y") - datetime.strptime(old, "%d/%m/%Y")
            shifts[who].add(days.days)
    assert all(len(found) == 1 for found in shifts.values())
    assert len(set().union(*shifts.values())) > 1  # the window varies from person to person


_OTHER = {"id": "date/strftime/v1", "format": "%d.%m.%Y"}
_ISO_READ = {"id": "date/strptime/v1", "format": "%Y-%m-%d"}
_DAYS = ["02/01/2026", "05/03/2026"]
_ISO_DAYS = ["2026-01-02", "2026-03-05"]


def _key(
    name: str,
    output: dict[str, Any] | None,
    *,
    read: dict[str, Any] = READ,
    policy: str = "fail",
    namespace: str = "dates",
) -> dict[str, Any]:
    spec = {**date_column(output), "name": name, "parse_format": read, "error_policy": policy}
    return {**spec, "namespace": namespace}


def _link(
    tmp_path: Path,
    tables: dict[str, tuple[list[dict[str, Any]], dict[str, list[str]]]],
    links: list[tuple[str, list[str], str, list[str]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    raw: dict[str, Any] = {}
    sources = {}
    for table, (columns, data) in tables.items():
        rows = [list(r) for r in zip(*data.values(), strict=True)]
        path = write_csv(tmp_path / f"{table}.csv", list(data), rows)
        sources[table] = text_table(**data)
        if not raw:
            raw = config(columns, source_path=path, table=table)
            continue
        raw["sources"][table] = {"type": "file", "format": "csv", "has_header": True, "path": path}
        raw["targets"][table] = {"type": "file", "format": "csv", "path": path + ".out"}
        raw["tables"].append({"name": table, "columns": columns})
    raw["relationships"] = [
        {
            "parent": {"table": parent, "columns": parent_columns},
            "children": [{"table": child, "columns": child_columns}],
            "orphan_policy": "preserve",
            "namespace": "dates",
        }
        for parent, parent_columns, child, child_columns in links
    ]
    return raw, sources


def _two(
    parent: dict[str, Any], child: dict[str, Any], child_days: list[str] = _DAYS
) -> tuple[dict[str, Any], list[tuple[str, list[str], str, list[str]]]]:
    tables = {"p": ([parent], {"day": _DAYS}), "c": ([child], {"day": child_days})}
    return tables, [("p", ["day"], "c", ["day"])]


@pytest.mark.parametrize("policy", ["fail", "null"])
@pytest.mark.parametrize(
    ("parent", "child"),
    [(None, WRITE), (WRITE, None), (WRITE, _OTHER), ({"id": "date/iso8601/v1"}, None)],
    ids=["child only", "parent only", "two formats", "iso and none"],
)
def test_a_link_whose_ends_write_the_key_differently_is_refused_at_compile(
    tmp_path: Path, parent: Any, child: Any, policy: str
) -> None:
    ends = _key("day", parent, policy=policy), _key("day", child, policy=policy)
    raw, sources = _link(tmp_path, *_two(*ends))
    with pytest.raises(PlanCompileError, match="Give both the same output_format") as info:
        run(raw, sources)
    assert info.value.code == "declared_type_strategy_incompatible"
    assert info.value.path == "tables.c.columns.day"
    assert info.value.reference == "p.day"


_JOINED = ["02/01/2026", "04/04/2026"]
_SAME = {
    "plain": _two(_key("day", WRITE), _key("day", WRITE)),
    "error policy null": _two(_key("day", WRITE, policy="null"), _key("day", WRITE, policy="null")),
    "input formats differ": _two(_key("day", WRITE), _key("day", WRITE, read=_ISO_READ), _ISO_DAYS),
    "composite": (
        {
            table: (
                [_key("a", WRITE), _key("b", WRITE, namespace="more")],
                {"a": _DAYS, "b": _DAYS[::-1]},
            )
            for table in ("p", "c")
        },
        [("p", ["a", "b"], "c", ["a", "b"])],
    ),
    "self": (
        {"s": ([_key("day", WRITE), _key("up", WRITE)], {"day": _DAYS, "up": _DAYS[::-1]})},
        [("s", ["day"], "s", ["up"])],
    ),
    "chain": (
        {table: ([_key("day", WRITE)], {"day": _DAYS}) for table in ("p", "c", "g")},
        [("p", ["day"], "c", ["day"]), ("c", ["day"], "g", ["day"])],
    ),
}


@pytest.mark.parametrize("lane", ["full_frame", "sequential"])
@pytest.mark.parametrize("shape", list(_SAME))
def test_a_link_whose_ends_write_the_key_the_same_way_joins(
    tmp_path: Path, shape: str, lane: str
) -> None:
    tables, links = _SAME[shape]
    raw, sources = _link(tmp_path, tables, links)
    out = run(raw, sources, execution_mode=lane).outputs
    for parent, parent_columns, child, child_columns in links:
        for above, below in zip(parent_columns, child_columns, strict=True):
            keys = out[parent].column(above).to_pylist()
            assert set(out[child].column(below).to_pylist()) <= set(keys)
            assert set(keys) == set(_JOINED)


@pytest.mark.parametrize("lane", ["full_frame", "sequential"])
def test_a_link_without_output_formats_joins_across_input_formats(
    tmp_path: Path, lane: str
) -> None:
    ends = _key("day", None), _key("day", None, read=_ISO_READ)
    raw, sources = _link(tmp_path, *_two(*ends, _ISO_DAYS))
    out = run(raw, sources, execution_mode=lane).outputs
    assert out["c"].column("day").to_pylist() == out["p"].column("day").to_pylist()


@pytest.mark.parametrize("declared", ["p", "c"])
def test_a_link_with_one_declared_end_is_refused_at_compile(tmp_path: Path, declared: str) -> None:
    plain = column(
        "day",
        "date_shift",
        provider_config={"min_days": 30, "max_days": 30, "date_format": "%d/%m/%Y"},
        namespace="dates",
    )
    typed = _key("day", None)
    ends = (typed, plain) if declared == "p" else (plain, typed)
    raw, sources = _link(tmp_path, *_two(*ends))
    with pytest.raises(PlanCompileError) as info:
        run(raw, sources)
    assert info.value.code == "declared_type_strategy_incompatible"


def test_the_refusal_names_the_parent_when_its_table_and_column_names_are_long(
    tmp_path: Path,
) -> None:
    # 64 + 1 + 64 characters: each name is valid alone, the joined text is over the name limit.
    table, key = "p" * 64, "k" * 64
    tables = {
        table: ([_key(key, WRITE)], {key: _DAYS}),
        "c": ([_key("day", None)], {"day": _DAYS}),
    }
    raw, sources = _link(tmp_path, tables, [(table, [key], "c", ["day"])])
    with pytest.raises(PlanCompileError) as info:
        run(raw, sources)
    error = info.value
    assert error.code == "declared_type_strategy_incompatible"
    assert error.path == "tables.c.columns.day"
    assert error.reference == f"{table}.{key}"
    again = pickle.loads(pickle.dumps(error))  # noqa: S301 - our own exception
    for restored in (copy.copy(error), copy.deepcopy(error), again):
        assert (restored.code, restored.path, restored.reference) == (
            error.code,
            error.path,
            error.reference,
        )
