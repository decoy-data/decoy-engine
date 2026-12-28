"""`decoy init` writes the ZIP reader of `geo_generalize` for every ZIP column.

All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import detector_entry, scan_sources, starter_config
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteKind

ENTRY = {
    "name": "zip",
    "strategy": "geo_generalize",
    "provider_config": {"type": "zip", "cascade": ["zip3", "suppress"]},
}
EMPTY = "a cell can come out empty"
ROWS = 60
# Most values are full ZIP codes, so that the detector decides the column.
FULL = ["60601"] * 9


def _result(root: Path, values: list[Any], fmt: str, writer: str = "") -> tuple[Any, list[Any]]:
    """The starter of one `zip` column and the column the run writes from it. `writer="arrow"` is a
    Parquet file with no pandas metadata."""
    path = root / f"t.{fmt}"
    if writer == "arrow":
        source = pa.table({"zip": pa.array(values)})
        pq.write_table(source, path)
    elif fmt == "parquet":
        numbers = any(isinstance(v, int) for v in values)
        column = pd.array(values, dtype="Int64" if numbers else "string")
        pd.DataFrame({"zip": column}).to_parquet(path, index=False)
        source = pq.read_table(path)
    else:
        cells = [None if v is None else str(v) for v in values]
        pd.DataFrame({"zip": cells}).to_csv(path, index=False)
        source = pa.table({"zip": pa.array(cells, type=pa.string())})
    descriptor: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        descriptor["has_header"] = True
    built = starter_config(scan_sources({"t": descriptor}))
    config = PipelineConfig.model_validate(built.config).model_dump()
    out = run_pipeline(config, sources={"t": source}, engine_version="test").outputs["t"]
    return built, out.column("zip").to_pylist()


def test_the_note_says_first_that_a_cell_can_be_empty(tmp_path: Path) -> None:
    built, _ = _result(tmp_path, [60000 + i for i in range(200)], "parquet")
    note = built.reasons[("t", "zip")]
    assert note.short == f"found us_zip; {EMPTY}; number becomes text, values can repeat"
    assert "at most 3 characters" in built.notes[("t", "zip")]


def test_the_starter_entry_and_its_texts(tmp_path: Path) -> None:
    assert detector_entry("us_zip", "zip") == ENTRY
    built, _ = _result(tmp_path, ["60601", "10001"] * ROWS, "csv")
    note = built.reasons[("t", "zip")]
    assert note.short == f"found us_zip; {EMPTY}"
    assert note.kinds == (NoteKind.REGEX, NoteKind.CAN_BE_EMPTY)
    assert NOTE_LEGEND[NoteKind.CAN_BE_EMPTY] == (
        "a cell can come out empty: not a 5 or 9 digit ZIP code, or its 3-digit area is withheld."
    )
    assert built.notes[("t", "zip")].startswith(
        "The scan detected US ZIP codes. geo_generalize keeps the first 3 digits. A cell comes "
        "out empty when it is not a 5 or 9 digit ZIP code, or when its 3-digit area is "
        "withheld: 20,000 people or fewer in the 2000 or 2020 Census, or not known. A ZIP code that lost its leading zero is not repaired: store "
        "ZIP codes as text with all their digits. If you need a full ZIP code, use faker with "
        "provider: address_zip."
    )


@pytest.mark.parametrize(
    ("values", "fmt"),
    [
        ([60601, 2134, 3601, 606, 10001, None], "parquet"),
        ([60601, 2134, 3601, 606, 10001], "csv"),
        (["60601-1234", "2134", "3601", "606", "10001"], "csv"),
        (["60601", "2134", "3601", "606", "10001", None], "parquet"),
    ],
    ids=["numbers", "csv", "zip-plus-4", "text"],
)
def test_no_wrong_digits_come_out(tmp_path: Path, values: list[Any], fmt: str) -> None:
    number = fmt == "parquet" and isinstance(values[0], int)
    more = [int(v) for v in FULL] if number else FULL
    _, out = _result(tmp_path, [*values, *more] * 40, fmt)
    first = out[: len(values)]
    assert first[0] == "606" and first[4] == "100"
    assert all(cell in ("", None) for cell in [*first[1:4], *first[5:]])
    assert out[len(values)] == "606"


def test_full_digit_text_keeps_the_large_areas(tmp_path: Path) -> None:
    _, out = _result(tmp_path, ["02134", "03601", "00606", *FULL] * 40, "csv")
    assert out[:3] == ["021", "", "006"]


def test_a_short_zip_after_the_scanned_rows_comes_out_empty(tmp_path: Path) -> None:
    _, out = _result(tmp_path, ["60601"] * 11_999 + ["2134"], "csv")
    assert out[-1] == "" and out[0] == "606"


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize(
    ("fmt", "writer", "codes"),
    [
        ("csv", "", [60601, 10001, 94110]),
        ("csv", "", ["02134", "07030", "06103"]),
        ("parquet", "", [60601, 10001, 94110]),
        ("parquet", "arrow", [60601, 10001, 94110]),
        ("parquet", "", ["02134", "07030", "06103"]),
        ("parquet", "arrow", ["02134", "07030", "06103"]),
    ],
)
def test_an_empty_cell_or_leading_zeros_get_the_zip_rule(
    tmp_path: Path, fmt: str, writer: str, codes: list[Any], empty: bool
) -> None:
    values = codes * ROWS
    if empty:
        values[7] = None
    built, out = _result(tmp_path, values, fmt, writer)
    assert built.config["tables"][0]["columns"] == [ENTRY]
    assert built.reasons[("t", "zip")].parts[0].text == "found us_zip"
    assert [cell or None for cell in out] == [None if v is None else str(v)[:3] for v in values]
