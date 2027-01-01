"""Jobs over declared columns that two test folders share: the routes under tests/unit and the
native way under tests/native, where the add-on is installed. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine import route_summary
from decoy_engine.profile import build_lazy_source
from tests.acceptance._f06_support import INT64, column, config, run, text_table, write_csv

READ = {"id": "date/strptime/v1", "format": "%d/%m/%Y"}
WRITE = {"id": "date/strftime/v1", "format": "%m/%d/%Y"}
# 2 January, a second date, a missing value and a cell that does not parse.
CELLS = ["02/01/2026", "05/03/2026", "", "bad"]
SHIFTED = ["02/01/2026", "04/04/2026", None, None]  # both dates moved 30 days
PRESERVED = ["02/01/2026", "03/05/2026", None, None]  # 5 March is listed to be kept
REPEATS = 50


def date_column(output: dict[str, Any] | None = WRITE, *, preserve: bool = False) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "logical_type": "date",
        "parse_format": READ,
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


def rows() -> tuple[list[str], list[str]]:
    ids = [f"P{i:05d}" for i in range(len(CELLS) * REPEATS)]
    return ids, CELLS * REPEATS


def one_table(tmp_path: Path, preserve: bool, **kwargs: Any) -> Any:
    ids, cells = rows()
    path = write_csv(
        tmp_path / "t.csv", ["id", "seen"], [list(r) for r in zip(ids, cells, strict=True)]
    )
    columns = [column("id"), date_column(preserve=preserve)]
    raw = config(columns, source_path=path, table="t")
    return run(raw, {"t": text_table(id=ids, seen=cells)}, **kwargs)


ONE_TABLE = {"full_frame": {}, "chunked": {"auto_chunk_threshold_rows": 10}}
# Two batches with different dictionaries, a missing value in each, and a cell that will not parse.
CASES = {
    "string": (
        {"id": "string/exact/v1"},
        ["north", "south", None, "north"],
        ["east", None, "west", "east"],
    ),
    "integer": (INT64, ["1", "2", None, "x"], ["30", None, "40", "30"]),
    "date": (
        {"id": "date/iso8601/v1"},
        ["2026-01-02", "2026-03-04", None, "x"],
        ["2027-05-06", None, "2027-07-08", "2027-05-06"],
    ),
}
REPEAT = 25
# Cells that will not parse and so are emptied; a value missing in the source is not counted.
EMPTIED = {"string": 0, "integer": 25, "date": 25}


def job(tmp_path: Path, logical: str, strategy: str, encoded: bool) -> tuple[Any, dict[str, Any]]:
    parse, first, second = CASES[logical]
    batches = [pa.array(cells * REPEAT, pa.string()) for cells in (first, second)]
    if encoded:
        batches = [batch.dictionary_encode() for batch in batches]
    table = pa.table({"value": pa.chunked_array(batches)})
    folder = tmp_path / ("dict" if encoded else "plain")
    folder.mkdir()
    path = folder / "t.parquet"
    pq.write_table(table, path, row_group_size=len(first) * REPEAT)
    extra: dict[str, Any] = {"namespace": "value"} if strategy == "hash" else {}
    declared = column(
        "value",
        strategy,
        logical_type=logical,
        parse_format=parse,
        error_policy="null",
        **extra,
    )
    raw = config([declared], source_path=str(path), table="t")
    raw["sources"]["t"] = {"type": "file", "format": "parquet", "path": str(path)}
    raw["targets"]["t"] = {"type": "file", "format": "parquet", "path": str(folder / "o.parquet")}
    read = pq.read_table(path)
    assert pa.types.is_dictionary(read.schema.field("value").type) is encoded
    if encoded:  # two batches come back, and each has its own dictionary
        chunks = read.column("value").chunks
        assert len(chunks) == 2 and not chunks[0].dictionary.equals(chunks[1].dictionary)
    return raw, {"t": read}


def run_outcome(result: Any) -> tuple[Any, ...]:
    out = result.outputs["t"]
    counts = result.quality_metrics["declared_casting"]["by_table"].get("t", {})
    emptied = counts.get("by_column", {}).get("value", {}).get("parse_null", 0)
    summary = route_summary(result.quality_metrics)
    return (
        out.schema,
        out.column("value").to_pylist(),
        emptied,
        summary.route,
        summary.executed_backends,
    )


def both(tmp_path: Path, logical: str, strategy: str, source: str, lane: str) -> list[Any]:
    found = []
    for encoded in (False, True):
        raw, sources = job(tmp_path, logical, strategy, encoded)
        if source == "lazy":
            sources = {"t": build_lazy_source("t", raw["sources"]["t"])}
        chunked = {"auto_chunk_threshold_rows": 10, "chunk_size_rows": 100}
        kwargs: dict[str, Any] = chunked if lane == "chunked" else {}
        outcome = run_outcome(run(raw, sources, **kwargs))
        assert outcome[2] == EMPTIED[logical]
        assert outcome[3] == ("auto_chunk" if lane == "chunked" else "full_frame")
        found.append(outcome)
    return found
