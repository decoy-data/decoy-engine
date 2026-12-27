"""Each starter rule on each stored type, CSV and Parquet: the note against the real output.

The new type of a column is the one fact no strategy contract states, so this is what holds it.
All values are made up.
"""

from __future__ import annotations

import datetime as dt
import io
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.distribution_behavior import NULLS_NOT_PRESERVED
from decoy_engine.errors import DecoyError
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import build_entry, detector_entry, recommendations, scan_sources
from decoy_engine.profiling.starter import column_fit

ROWS = 200


def _starters() -> dict[str, dict[str, Any]]:
    """Every column entry the starter can write, one per distinct rule."""
    entries = [
        build_entry("hash", "v", namespace="v"),
        build_entry("redact", "v"),
    ]
    for detector_id in recommendations.DETECTOR_DESCRIPTORS:
        entry = detector_entry(detector_id, "v", date_format="%Y-%m-%d")
        if entry is not None:
            entries.append(entry)
    found: dict[str, dict[str, Any]] = {}
    for entry in entries:
        label = "-".join(filter(None, (entry["strategy"], entry.get("provider"))))
        found.setdefault(label, entry)
    return found


STARTERS = _starters()
FORMATS = ("csv", "parquet")
TYPES = ("text", "integer", "float", "decimal", "date", "timestamp", "timestamp_tz", "boolean")

# (strategy, stored type, format) the run refuses, so there is no output to compare.
_REFUSED = {
    *(("date_shift", k, f) for k in ("integer", "float", "decimal", "boolean") for f in FORMATS),
    ("date_shift", "timestamp", "csv"),
    ("date_shift", "timestamp", "parquet"),
    ("date_shift", "timestamp_tz", "csv"),
    *(("fpe", k, "parquet") for k in ("float", "decimal", "date", "timestamp", "boolean")),
    ("fpe", "timestamp_tz", "parquet"),
    ("fpe", "boolean", "csv"),
    ("hash", "float", "parquet"),
    ("hash", "timestamp", "parquet"),
}
# The ZIP rule reads the text of a ZIP code, so only these types are ever written with it: the
# detector sees no ZIP code in a float, a date or a boolean.
_ZIP_TYPES = ("text", "integer")
CASES = [
    (label, kind, fmt)
    for label, entry in sorted(STARTERS.items())
    for kind in TYPES
    for fmt in FORMATS
    if (entry["strategy"], kind, fmt) not in _REFUSED
    and (entry["strategy"] != "geo_generalize" or kind in _ZIP_TYPES)
]
REFUSED_CASES = [
    (label, kind, fmt)
    for label, entry in sorted(STARTERS.items())
    for kind in TYPES
    for fmt in FORMATS
    if (entry["strategy"], kind, fmt) in _REFUSED
]


def _luhn(body: int) -> int:
    digits = [int(d) for d in str(body)]
    total = sum(sum(divmod(d * 2, 10)) if i % 2 == 0 else d for i, d in enumerate(digits[::-1]))
    return body * 10 + (-total % 10)


def _column(kind: str, strategy: str, fmt: str) -> pa.Array:
    # Dates lie further apart than a shift can move them: `date_shift` adds no repeat text.
    days = [dt.date(1700, 1, 1) + dt.timedelta(days=800 * i) for i in range(ROWS)]
    values: list[Any]
    if kind == "text" and strategy == "date_shift":
        values, arrow_type = [d.isoformat() for d in days], pa.string()
    elif strategy == "geo_generalize":
        codes = [f"{area}{i:02d}" for area in ("606", "100") for i in range(ROWS // 2)]
        values = codes if kind == "text" else [int(c) for c in codes]
        arrow_type = pa.string() if kind == "text" else pa.int64()
    elif kind == "text":
        values, arrow_type = [str(_luhn(400000000000000 + i)) for i in range(ROWS)], pa.string()
    elif kind == "integer":
        values, arrow_type = [_luhn(400000000000000 + i) for i in range(ROWS)], pa.int64()
    elif kind == "float":
        values, arrow_type = [1000000.5 + i for i in range(ROWS)], pa.float64()
    elif kind == "decimal":
        values, arrow_type = [Decimal(1000000 + i) + Decimal("0.25") for i in range(ROWS)], None
    elif kind == "date":
        values, arrow_type = days, pa.date32()
    elif kind == "timestamp":
        values = [dt.datetime.combine(d, dt.time(12, 30)) for d in days]
        arrow_type = pa.timestamp("us")
    elif kind == "timestamp_tz":
        values = [dt.datetime.combine(d, dt.time(12, 30), dt.timezone.utc) for d in days]
        arrow_type = pa.timestamp("us", tz="UTC")
    else:
        values, arrow_type = [i % 2 == 0 for i in range(ROWS)], pa.bool_()
    # One blank, except in a CSV true/false column: with a blank the scan reads that column as
    # mixed text, so the note cannot name the old type. A Parquet column states it.
    # `truncate` also has none on integers: the run refuses a blank there.
    no_blank = (kind == "boolean" and fmt == "csv") or (kind, strategy) == ("integer", "truncate")
    if not no_blank:
        values = [None, *values[1:]]
    return pa.array(values, type=arrow_type)


def _family(column: pa.ChunkedArray, fmt: str) -> str:
    """What a reader of the file sees: the Parquet type, or the type a CSV reader infers."""
    if fmt == "csv":
        text = pd.DataFrame({"v": column.to_pandas()}).to_csv(index=False)
        column = pa.chunked_array([pa.array(pd.read_csv(io.StringIO(text))["v"])])
    t = column.type
    if pa.types.is_integer(t) or pa.types.is_floating(t) or pa.types.is_decimal(t):
        return "number"
    if pa.types.is_date(t) or pa.types.is_timestamp(t):
        return "date"
    return "true/false" if pa.types.is_boolean(t) else "text"


def _cells(column: pa.ChunkedArray) -> list[str | None]:
    return [None if v is None else str(v) for v in column.to_pylist()]


def _write(path: Path, column: pa.Array, fmt: str) -> pa.Table:
    """Write the source and return it as `decoy run` reads it: a CSV is all text."""
    table = pa.table({"v": column})
    if fmt == "parquet":
        pq.write_table(table, path)
        return pq.read_table(path)
    pd.DataFrame({"v": _cells(table.column("v"))}).to_csv(path, index=False)
    frame = pd.read_csv(path, dtype=str, skip_blank_lines=False)
    return pa.table({"v": pa.array(frame["v"], type=pa.string())})


def _run(tmp_path: Path, entry: dict[str, Any], kind: str, fmt: str) -> tuple[Any, Any, Any]:
    """(the scan's column stats, the column before, the column after)."""
    path = tmp_path / f"t.{fmt}"
    source = _write(path, _column(kind, entry["strategy"], fmt), fmt)
    descriptor: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        descriptor["has_header"] = True
    (stats,) = scan_sources({"t": descriptor}).tables[0].profile.fields
    config = {
        "version": 2,
        "global_settings": {},
        "sources": {"t": descriptor},
        "tables": [{"name": "t", "columns": [entry]}],
        "relationships": [],
        "targets": {"t": {"type": "file", "format": fmt, "path": str(tmp_path / f"out.{fmt}")}},
    }
    result = run_pipeline(
        PipelineConfig.model_validate(config).model_dump(),
        sources={"t": source},
        engine_version="test",
    )
    return stats, source.column("v"), result.outputs["t"].column("v")


@pytest.mark.parametrize(("label", "kind", "fmt"), REFUSED_CASES)
def test_a_case_left_out_is_one_the_run_refuses(
    tmp_path: Path, label: str, kind: str, fmt: str
) -> None:
    with pytest.raises(DecoyError):
        _run(tmp_path, STARTERS[label], kind, fmt)


@pytest.mark.parametrize(("label", "kind", "fmt"), CASES)
def test_the_note_matches_the_real_output(tmp_path: Path, label: str, kind: str, fmt: str) -> None:
    entry = STARTERS[label]
    stats, before, after = _run(tmp_path, entry, kind, fmt)
    fit = column_fit(entry, stats)
    old_cells, new_cells = _cells(before), _cells(after)
    if fit and fit.empties:
        new_cells = [c or None for c in new_cells]  # an emptied cell is "" in Parquet
    old = [c for c in old_cells if c is not None]
    new = [c for c in new_cells if c is not None]
    assert [c is None for c in new_cells] == [c is None for c in old_cells]

    was, now = _family(before, fmt), _family(after, fmt)
    assert (fit.was if fit else "") == (was if was != "text" and now == "text" else "")

    if fit and fit.width is not None:
        assert {len(c) for c in new} == {fit.width}
    if fit and fit.limit is not None:
        assert max(map(len, new)) == fit.limit
    if fit and fit.word:
        assert set(new) == {fit.word}
    if not (fit and (fit.width or fit.limit or fit.word or fit.length_varies)):
        assert max(map(len, new)) == max(map(len, old))

    lost = len(set(old)) == len(old) and len(set(new)) < len(new)
    if lost:
        assert fit and (fit.repeats or fit.word)
    if fit and fit.repeats:
        assert entry["strategy"] in {"faker", "truncate", "geo_generalize"}
        assert len(set(old)) == len(old)


def test_no_starter_writes_a_blank_where_the_source_had_none() -> None:
    """A starter whose blanks may differ from the source says so; a new one fails here."""
    assert {e["strategy"] for e in STARTERS.values()} & NULLS_NOT_PRESERVED == {"geo_generalize"}
    assert column_fit(STARTERS["geo_generalize"], None).empties
