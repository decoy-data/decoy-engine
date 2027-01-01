"""A declared date with an `output_format` is shifted as a date and rendered once, on every route.

The declared parse format is how the cell is read, the `output_format` how it is written. All
values are made up.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tests.acceptance._f06_support import column, config, run, text_table, write_csv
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
