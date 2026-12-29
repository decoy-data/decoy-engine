"""A word such as `NA` in a CSV column with a declared type is the text it is, on every read.

An empty field is an empty cell. A column without a declared type keeps the words of pandas as
empty cells. The run, the profile and every reader agree.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import RunTuning, read_csv_source, resolve_csv_dialect
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import DeclaredCastValueError
from decoy_engine.io import PANDAS_DEFAULT_NA_VALUES
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.profile._lazy_csv import read_as_declared
from tests.acceptance._f06_support import INT64, ISO_DATE, column, config, validate

WORDS = [word for word in PANDAS_DEFAULT_NA_VALUES if word]
INTEGER = {"logical_type": "integer", "parse_format": INT64}
DATE = {"logical_type": "date", "parse_format": ISO_DATE}
TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
ROUTES: dict[str, dict[str, Any]] = {
    "default": {},
    "full_frame": {
        "execution_mode": "full_frame",
        "auto_chunk": False,
        "tuning": RunTuning(unified_slice=False),
    },
    "sequential": {"execution_mode": "sequential"},
    "chunked": {"auto_chunk": True, "chunk_size_rows": 2, "auto_chunk_threshold_rows": 1},
}


def _config(
    folder: Path, cells: list[str], declared: dict[str, Any], sep: str = ",", *, edge: bool = False
) -> Any:
    """Table `t` with `id`, the declared column `v` and the undeclared column `u`, the same cells.

    `edge` adds two tables with a relationship: the sequential route takes no job without one."""
    lines = [sep.join(("id", "v", "u"))]
    lines += [sep.join((str(at), cell, cell)) for at, cell in enumerate(cells)]
    path = folder / "t.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    raw = config(
        [column("id"), column("v", **declared), column("u")], source_path=str(path), table="t"
    )
    raw["sources"]["t"]["delimiter"] = sep
    for name in ("parent", "child") if edge else ():
        other = folder / f"{name}.csv"
        other.write_text("x\n1\n", encoding="utf-8")
        extra = config([column("x")], source_path=str(other), table=name)
        raw["tables"].insert(0, extra["tables"][0])
        for key in ("sources", "targets"):
            raw[key][name] = extra[key][name]
    if edge:
        raw["relationships"] = [
            {
                "parent": {"table": "parent", "columns": ["x"]},
                "children": [{"table": "child", "columns": ["x"]}],
                "orphan_policy": "preserve",
                "namespace": "edge",
            }
        ]
    return validate(raw)


def _run(cfg: Any, route: str = "default", source: str = "lazy") -> Any:
    descriptor = cfg["sources"]["t"]
    table: Any = build_lazy_source("t", descriptor)
    if source == "resident":
        dialect = resolve_csv_dialect(profile_descriptors(cfg)["t"])
        frame = read_csv_source(descriptor["path"], dialect, table="t", dtype=str)
        table = pa.Table.from_pandas(frame, preserve_index=False)
    others = {n: build_lazy_source(n, d) for n, d in cfg["sources"].items() if n != "t"}
    return run_pipeline(cfg, {**others, "t": table}, engine_version="words", **ROUTES[route])


def _counts(result: Any) -> dict[str, int]:
    tables = result.quality_metrics["declared_casting"]["by_table"]
    return dict(tables.get("t", {}).get("by_column", {}).get("v", {}))


@pytest.mark.parametrize("source", ["lazy", "resident"])
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("declared", [INTEGER, DATE], ids=["integer", "date"])
def test_a_word_stops_the_run_and_the_error_says_what_to_do(
    declared: dict[str, Any], route: str, source: str, tmp_path: Path
) -> None:
    cfg = _config(tmp_path, ["", "", "NA"], declared, edge=route == "sequential")
    with pytest.raises(DeclaredCastValueError) as caught:
        _run(cfg, route, source)
    error = caught.value
    assert error.column == "v"
    assert "sentinel_to_null" in str(error)


@pytest.mark.parametrize("word", WORDS)
def test_every_word_is_text_in_a_declared_text_column(word: str, tmp_path: Path) -> None:
    out = _run(_config(tmp_path, ["x", word, f'"{word}"', "", '""'], TEXT)).outputs["t"]
    assert out["v"].to_pylist() == ["x", word, word, None, None]
    assert out["u"].to_pylist() == ["x", None, None, None, None]


@pytest.mark.parametrize("source", ["lazy", "resident"])
@pytest.mark.parametrize("route", ROUTES)
def test_the_other_choices_of_a_number_column(route: str, source: str, tmp_path: Path) -> None:
    cells = ["7", "", "NA", "n/a", "9"]
    listed = {"id": "sentinel/exact/v1", "values": ["NA"]}
    rule = {**INTEGER, "error_policy": "null", "sentinel_to_null": listed}
    cfg = _config(tmp_path, cells, rule, edge=route == "sequential")
    result = _run(cfg, route, source)
    assert result.outputs["t"]["v"].to_pylist() == [7, None, None, None, 9]
    counts = _counts(result)
    assert (counts["sentinel_to_null"], counts["parse_null"]) == (1, 1)  # NA, n/a


@pytest.mark.parametrize("source", ["lazy", "resident"])
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("policy", ["fail", "null"])
@pytest.mark.parametrize("cells", [["7", "", '""'], ["", "", '""']], ids=["some", "every cell"])
def test_an_empty_field_is_an_empty_cell(
    cells: list[str], policy: str, route: str, source: str, tmp_path: Path
) -> None:
    rule = {**INTEGER, "error_policy": policy}
    result = _run(_config(tmp_path, cells, rule, edge=route == "sequential"), route, source)
    assert result.outputs["t"]["v"].to_pylist() == [7 if cells[0] else None, None, None]
    assert not any(_counts(result).values())


def _frames() -> dict[str, Callable[[Any], Any]]:
    def whole(cfg: Any, **options: Any) -> pd.DataFrame:
        descriptor = profile_descriptors(cfg)["t"]
        read = read_csv_source(
            descriptor["path"], resolve_csv_dialect(descriptor), table="t", **options
        )
        return read if isinstance(read, pd.DataFrame) else pd.concat(list(read))

    return {
        "inferred": lambda cfg: whole(cfg),
        "text": lambda cfg: whole(cfg, dtype=str),
        "inferred chunks": lambda cfg: whole(cfg, chunksize=2),
        "text chunks": lambda cfg: whole(cfg, dtype=str, chunksize=2),
        "one column": lambda cfg: whole(cfg, dtype=str, columns=["v", "u"]),
    }


# `§` is two bytes, so pandas takes its Python parser.
@pytest.mark.parametrize("sep", [",", "\t", "§"], ids=["comma", "tab", "two bytes"])
@pytest.mark.parametrize("header", [True, False], ids=["header", "headerless"])
@pytest.mark.parametrize("read", _frames())
def test_every_csv_read_follows_the_rule(read: str, header: bool, sep: str, tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x", "NA", "", "null"], TEXT, sep)
    if not header:
        path = Path(cfg["sources"]["t"]["path"])
        path.write_text(path.read_text("utf-8").split("\n", 1)[1], "utf-8")
        cfg["sources"]["t"].update(has_header=False, column_names=["id", "v", "u"])
    frame = _frames()[read](cfg)
    assert [None if pd.isna(c) else c for c in frame["v"]] == ["x", "NA", None, "null"]
    assert frame["u"].isna().tolist() == [False, True, True, True]


def test_the_profile_counts_the_empty_cells_that_the_run_sees(tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x", "NA", "", "null", "y"], TEXT)
    counted = {c.name: c.null_count for c in profile_source(cfg, seed=7).tables[0].columns}
    out = _run(cfg).outputs["t"]
    assert counted == {"id": 0, "v": 1, "u": 3}
    assert {name: out[name].null_count for name in counted} == counted


def test_the_names_of_a_header_file_take_the_declared_type_too(tmp_path: Path) -> None:
    cfg = _config(tmp_path, ["x", "NA", ""], TEXT)
    path = Path(cfg["sources"]["t"]["path"])
    names, rows = path.read_text("utf-8").split("\n", 1)
    path.write_text(rows, "utf-8")
    (tmp_path / "names.csv").write_text(names + "\n", "utf-8")
    cfg["sources"]["t"].update(has_header=False, column_names_file=str(tmp_path / "names.csv"))
    for source in ("lazy", "resident"):
        assert _run(cfg, source=source).outputs["t"]["v"].to_pylist() == ["x", "NA", None]


def test_a_source_counted_before_the_run_is_counted_again(tmp_path: Path) -> None:
    """Its first count took `NA` for an empty cell, and the routes read that count."""
    cfg = _config(tmp_path, ["x", "NA", ""], TEXT)
    given = build_lazy_source("t", cfg["sources"]["t"])
    assert given is not None and given.column_null_counts()["v"] == 2
    read = read_as_declared({"t": given}, cfg)["t"]
    assert read.column_null_counts()["v"] == 1
    assert given.column_null_counts()["v"] == 2  # the caller's source is not changed
