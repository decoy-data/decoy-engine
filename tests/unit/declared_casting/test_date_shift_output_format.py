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

from tests.acceptance._f06_support import column, config, run, text_table, write_csv
from tests.native._declared_casting_support import (
    ONE_TABLE,
    PRESERVED,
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


@pytest.mark.parametrize("lane", ["full_frame", "sequential"])
def test_a_date_as_a_linked_key_with_one_formatted_end_is_still_refused(
    tmp_path: Path, lane: str
) -> None:
    # Not supported: the child copies the parent's written text, which its format cannot render.
    days = ["02/01/2026", "05/03/2026"]
    path = write_csv(tmp_path / "p.csv", ["day"], [[d] for d in days])
    child = write_csv(tmp_path / "c.csv", ["day"], [[d] for d in days])

    def key(output: dict[str, Any] | None) -> dict[str, Any]:
        spec = {**date_column(output), "name": "day", "error_policy": "fail"}
        return {**spec, "namespace": "dates"}

    raw = config([key(None)], source_path=path, table="p")
    raw["sources"]["c"] = {"type": "file", "format": "csv", "has_header": True, "path": child}
    raw["targets"]["c"] = {"type": "file", "format": "csv", "path": child + ".out"}
    raw["tables"].append({"name": "c", "columns": [key(WRITE)]})
    raw["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["day"]},
            "children": [{"table": "c", "columns": ["day"]}],
            "orphan_policy": "preserve",
            "namespace": "dates",
        }
    ]
    with pytest.raises(Exception, match="not a valid date under the declared format"):
        run(raw, {"p": text_table(day=days), "c": text_table(day=days)}, execution_mode=lane)
