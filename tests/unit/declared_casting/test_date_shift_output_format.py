"""A declared date with an `output_format` is shifted as a date and rendered once, on every route.

The declared parse format is how the cell is read, the `output_format` how it is written. All
values are made up.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.plan._errors import PlanCompileError
from tests.acceptance._f06_support import column, config, run, text_table, write_csv
from tests.native._chunked_entry_support import NEEDS_COMPANION
from tests.unit.execution._r3_scenarios import without_companion

_READ = {"id": "date/strptime/v1", "format": "%d/%m/%Y"}
_WRITE = {"id": "date/strftime/v1", "format": "%m/%d/%Y"}
# 2 January, a second date, a missing value and a cell that does not parse.
_CELLS = ["02/01/2026", "05/03/2026", "", "bad"]
_SHIFTED = ["02/01/2026", "04/04/2026", None, None]  # both dates moved 30 days
_PRESERVED = ["02/01/2026", "03/05/2026", None, None]  # 5 March is listed to be kept
_REPEATS = 50


def _date_column(
    output: dict[str, Any] | None = _WRITE, *, preserve: bool = False
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "logical_type": "date",
        "parse_format": _READ,
        "error_policy": "null",
        "sentinel_to_null": {"id": "sentinel/exact/v1", "values": [""]},
        "provider_config": {"min_days": 30, "max_days": 30},
        "namespace": "seen",
    }
    if output is not None:
        fields["output_format"] = output
    if preserve:  # a typed date only: a text one would need the `date_format` a declaration bars
        fields["provider_config"]["preserve_values"] = ["2026-03-05"]
    return column("seen", "date_shift", **fields)


def _rows() -> tuple[list[str], list[str]]:
    ids = [f"P{i:05d}" for i in range(len(_CELLS) * _REPEATS)]
    return ids, _CELLS * _REPEATS


def _one_table(tmp_path: Path, preserve: bool, **kwargs: Any) -> Any:
    ids, cells = _rows()
    path = write_csv(
        tmp_path / "t.csv", ["id", "seen"], [list(r) for r in zip(ids, cells, strict=True)]
    )
    columns = [column("id"), _date_column(preserve=preserve)]
    raw = config(columns, source_path=path, table="t")
    return run(raw, {"t": text_table(id=ids, seen=cells)}, **kwargs)


def _linked(tmp_path: Path, preserve: bool, **kwargs: Any) -> Any:
    ids, cells = _rows()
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
            "columns": [column("pid", "hash", namespace="ids"), _date_column(preserve=preserve)],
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


_ONE_TABLE = {"full_frame": {}, "chunked": {"auto_chunk_threshold_rows": 10}}
_LINKED = {
    "auto": {},
    "full_frame": {"execution_mode": "full_frame"},
    "sequential": {"execution_mode": "sequential"},
    "small_budget": {"out_of_core_budget_bytes": 64 << 20, "out_of_core_threshold_rows": 1},
}


def _check(result: Any, table: str, preserve: bool) -> None:
    expected = _PRESERVED if preserve else _SHIFTED
    assert result.outputs[table].column("seen").to_pylist() == expected * _REPEATS


@contextmanager
def _companion(state: str) -> Iterator[None]:
    if state == "absent":
        with without_companion():
            yield
    else:
        yield


@pytest.mark.parametrize("preserve", [False, True], ids=["shifted", "preserved"])
@pytest.mark.parametrize("companion", ["installed", "absent"])
@pytest.mark.parametrize("lane", list(_ONE_TABLE))
def test_one_table(tmp_path: Path, lane: str, companion: str, preserve: bool) -> None:
    with _companion(companion):
        _check(_one_table(tmp_path, preserve, **_ONE_TABLE[lane]), "t", preserve)


@pytest.mark.parametrize("preserve", [False, True], ids=["shifted", "preserved"])
@pytest.mark.parametrize("companion", ["installed", "absent"])
@pytest.mark.parametrize("lane", list(_LINKED))
def test_linked_tables(tmp_path: Path, lane: str, companion: str, preserve: bool) -> None:
    with _companion(companion):
        _check(_linked(tmp_path, preserve, **_LINKED[lane]), "c", preserve)


def test_without_an_output_format_the_text_output_is_unchanged(tmp_path: Path) -> None:
    ids, cells = _rows()
    path = write_csv(
        tmp_path / "t.csv", ["id", "seen"], [list(r) for r in zip(ids, cells, strict=True)]
    )
    raw = config([column("id"), _date_column(None)], source_path=path, table="t")
    result = run(raw, {"t": text_table(id=ids, seen=cells)})
    got = result.outputs["t"].column("seen").to_pylist()
    assert got == ["2026-02-01", "2026-04-04", None, None] * _REPEATS


@NEEDS_COMPANION
@pytest.mark.parametrize("lane", list(_ONE_TABLE))
def test_the_native_way_runs_where_the_add_on_is_installed(tmp_path: Path, lane: str) -> None:
    metrics = _one_table(tmp_path, False, **_ONE_TABLE[lane]).quality_metrics
    if lane == "chunked":
        ran = metrics["chunked_route"]["columns"]
    else:
        ran = metrics["unified_slice_activation"]["nodes"].values()
    seen = next(c for c in ran if c["strategy"] == "date_shift")
    assert seen["executed_backend"] == "rust_companion"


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
        spec = _date_column()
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
    read: dict[str, Any] = _READ,
    policy: str = "fail",
    namespace: str = "dates",
) -> dict[str, Any]:
    spec = {**_date_column(output), "name": name, "parse_format": read, "error_policy": policy}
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
    [(None, _WRITE), (_WRITE, None), (_WRITE, _OTHER), ({"id": "date/iso8601/v1"}, None)],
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
    "plain": _two(_key("day", _WRITE), _key("day", _WRITE)),
    "error policy null": _two(
        _key("day", _WRITE, policy="null"), _key("day", _WRITE, policy="null")
    ),
    "input formats differ": _two(
        _key("day", _WRITE), _key("day", _WRITE, read=_ISO_READ), _ISO_DAYS
    ),
    "composite": (
        {
            table: (
                [_key("a", _WRITE), _key("b", _WRITE, namespace="more")],
                {"a": _DAYS, "b": _DAYS[::-1]},
            )
            for table in ("p", "c")
        },
        [("p", ["a", "b"], "c", ["a", "b"])],
    ),
    "self": (
        {"s": ([_key("day", _WRITE), _key("up", _WRITE)], {"day": _DAYS, "up": _DAYS[::-1]})},
        [("s", ["day"], "s", ["up"])],
    ),
    "chain": (
        {table: ([_key("day", _WRITE)], {"day": _DAYS}) for table in ("p", "c", "g")},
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
