"""A column of whole decimals is judged like the column of whole numbers it is.

The detectors read its digits only when every non-empty cell of the column is whole. One cell
with a fraction keeps every cell as written. The answer belongs to the whole column, so a
reader that holds only a sample or a batch of it gives the same verdict.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import scan_set_to_dict, scan_sources
from decoy_engine.profile._pii import detect_pii_classes
from decoy_engine.profiling import starter_config
from decoy_engine.profiling._scan_text_checks import decimal_columns
from decoy_engine.verification import check_unmasked_columns, run_post_mask
from decoy_engine.verification.postmask._column_facts import column_facts
from decoy_engine.verification.postmask._kept import _survivor, rows_of
from decoy_engine.verification.postmask._stream_input import from_table

ROWS = 200


def _luhn(body: str) -> str:
    total = 0
    for position, digit in enumerate(reversed([int(c) for c in body])):
        value = digit * 2 if position % 2 == 0 else digit
        total += value - 9 if value > 9 else value
    return body + str((10 - total % 10) % 10)


_SSNS = [321540001 + 7 * i for i in range(ROWS)]
_CODES = [100 + i % 800 for i in range(ROWS)]
# column name -> (values, the detector that names them, the strategy `init` picks)
SENSITIVE: dict[str, tuple[list[int], str, str]] = {
    "ssn": (_SSNS, "ssn", "hash"),
    "phone": ([2125550100 + 3 * i for i in range(ROWS)], "us_phone", "faker"),
    "card_number": (
        [int(_luhn(str(411111110000000 + 11 * i))) for i in range(ROWS)],
        "pan",
        "fpe",
    ),
    "mrn": ([48213000 + 13 * i for i in range(ROWS)], "mrn", "hash"),
    "cvv": (_CODES, "cvv", "redact"),
    "cvv_id": (_CODES, "cvv", "redact"),
    "custno": (_SSNS, "ssn", "hash"),
}
PLACES = [(22, 2), (38, 10)]


def _column(values: list[Any], precision: int, scale: int) -> pa.Array:
    cells = [None if v is None else Decimal(v) for v in values]
    return pa.array(cells, pa.decimal128(precision, scale))


def _source(root: Path, name: str, array: pa.Array) -> dict[str, Any]:
    path = root / "t.parquet"
    pq.write_table(pa.table({name: array}), path)
    return {"type": "file", "format": "parquet", "path": str(path)}


def _config(name: str, *, rule: bool = True, **more: Any) -> dict[str, Any]:
    columns = [{"name": name, "strategy": "passthrough"}] if rule else []
    return {"version": 2, "tables": [{"name": "t", "columns": columns}], **more}


def _detected(scan: Any) -> list[str]:
    return [m.detector_id for m in scan.tables[0].profile.fields[0].detector_matches]


def _post(name: str, table: pa.Table, **config: Any) -> list[tuple[str, str]]:
    frame = table.to_pandas()
    report = run_post_mask(
        {"t": frame},
        {"t": frame.copy()},
        config=_config(name, post_scan={"integrity": True}, **config),
    )
    return [(r["detector_id"], r["severity"]) for r in report["residual_pii"]]


@pytest.mark.parametrize("precision, scale", PLACES)
@pytest.mark.parametrize("name", SENSITIVE)
def test_a_sensitive_number_in_whole_decimals_is_seen(
    tmp_path: Path, name: str, precision: int, scale: int
) -> None:
    values, detector, strategy = SENSITIVE[name]
    array = _column(values, precision, scale)
    scan = scan_sources({"t": _source(tmp_path, name, array)})
    assert detector in _detected(scan)
    assert starter_config(scan).config["tables"][0]["columns"][0]["strategy"] == strategy
    core = scan_set_to_dict(scan, detail=False)
    assert check_unmasked_columns(_config(name), core, report_only=True).status == "warned"
    fail = _config(name, pre_scan={"on_findings": "fail"})
    assert check_unmasked_columns(fail, core).status == "failed"
    table = pa.table({name: array})
    assert (detector, "warning") in _post(name, table)
    assert (detector, "fail") in _post(name, table, rule=False)
    assert detect_pii_classes(table.to_pandas(), "t")[name].value == detector


def _mixed(share: int) -> pa.Array:
    """SSN-shaped amounts: `share` percent are whole, the others have cents."""
    cells = [f"{v}.00" if i % 100 < share else f"{v}.37" for i, v in enumerate(_SSNS)]
    return _column(cells, 22, 2)


@pytest.mark.parametrize("share", [0, 30, 60, 90, 99])
@pytest.mark.parametrize("name", ["amount", "ssn"])
def test_one_cent_keeps_the_column_as_written(tmp_path: Path, name: str, share: int) -> None:
    array = _mixed(share)
    scan = scan_sources({"t": _source(tmp_path, name, array)})
    assert _detected(scan) == []
    core = scan_set_to_dict(scan, detail=False)
    fail = _config(name, pre_scan={"on_findings": "fail"})
    assert check_unmasked_columns(fail, core).status == "passed"
    assert _post(name, pa.table({name: array})) == []
    assert detect_pii_classes(pa.table({name: array}).to_pandas(), "t") == {}


def test_empty_cells_do_not_count(tmp_path: Path) -> None:
    array = _column([None, *_SSNS], 38, 10)
    assert "ssn" in _detected(scan_sources({"t": _source(tmp_path, "custno", array)}))


def test_a_frame_of_arrow_decimals_is_read_the_same() -> None:
    frame = pa.table({"custno": _column(_SSNS, 38, 10)}).to_pandas(types_mapper=pd.ArrowDtype)
    assert detect_pii_classes(frame, "t")["custno"].value == "ssn"


def test_text_that_is_written_as_money_stays_as_written() -> None:
    assert detect_pii_classes(pd.DataFrame({"custno": [f"{v}.00" for v in _SSNS]}), "t") == {}


@pytest.mark.parametrize(
    "sample", [{"sample_rows": 100}, {"sample_rows": 100, "strategy": "random"}]
)
@pytest.mark.parametrize("cents", [False, True])
def test_a_sample_scan_answers_for_the_whole_file(
    tmp_path: Path, sample: dict[str, Any], cents: bool
) -> None:
    values: list[Any] = [*_SSNS, *[f"{v}.37" if cents else v for v in _SSNS]]
    source = _source(tmp_path, "custno", _column(values, 22, 2))
    scan = scan_sources({"t": source}, **sample)
    assert ("ssn" in _detected(scan)) is not cents
    assert scan.tables[0].decimal_columns["custno"][:3] == (22, 2, not cents)


def test_a_cloud_source_is_not_read_again_and_proves_nothing() -> None:
    table = pa.table({"custno": _column(_SSNS, 22, 2)})
    found = decimal_columns({"type": "s3"}, table.schema, table.to_pandas(), reached_end=False)
    assert found["custno"][:3] == (22, 2, False)


@pytest.mark.parametrize("cents", [False, True])
def test_batches_answer_for_the_whole_column(tmp_path: Path, cents: bool) -> None:
    values: list[Any] = [*_SSNS, *_SSNS, *[f"{v}.37" if cents else v for v in _SSNS]]
    table = from_table("t", pa.table({"custno": _column(values, 22, 2)}))
    facts = column_facts(
        None, table, ["custno"], batch_rows=50, scratch=tmp_path, memory_limit="256MB"
    )
    assert ("ssn" in [d.detector_id for d in facts["custno"].detectors]) is not cents


@pytest.mark.parametrize("cents", [False, True])
def test_a_part_of_the_rows_keeps_the_answer_of_the_column(tmp_path: Path, cents: bool) -> None:
    values: list[Any] = [*_SSNS, *_SSNS, *[f"{v}.37" if cents else v for v in _SSNS]]
    table = from_table("t", pa.table({"custno": _column(values, 22, 2)}))
    whole_rows = rows_of(table, "custno", pd.Series(range(3 * ROWS)).lt(ROWS).to_numpy())
    facts = column_facts(None, whole_rows, ["custno"], scratch=tmp_path, memory_limit="256MB")
    assert ("ssn" in [d.detector_id for d in facts["custno"].detectors]) is not cents


@pytest.mark.parametrize("cents", [False, True])
def test_rows_that_kept_their_value_are_judged_by_the_whole_column(cents: bool) -> None:
    replaced: list[Any] = [f"{v}.37" if cents else v + 1 for v in _SSNS]
    source = from_table("t", pa.table({"custno": _column([*_SSNS, *_SSNS], 22, 2)}))
    output = from_table("t", pa.table({"custno": _column([*_SSNS, *replaced], 22, 2)}))
    survivor = _survivor(source, output, "custno", SimpleNamespace(spans=None))  # type: ignore[arg-type]
    assert (survivor is None) is cents


def test_whole_amounts_are_named_like_integers_and_can_be_confirmed(tmp_path: Path) -> None:
    """Five-digit whole amounts look like ZIP codes, as the same integer column does. The entry
    that confirms the column lets a run with `on_findings: fail` pass again."""
    values = [10_000 + 37 * i for i in range(ROWS)]
    integers = scan_sources({"t": _source(tmp_path, "amount", pa.array(values, pa.int64()))})
    assert _detected(integers) == ["us_zip"]
    scan = scan_sources({"t": _source(tmp_path, "amount", _column(values, 12, 2))})
    assert _detected(scan) == ["us_zip"]
    core = scan_set_to_dict(scan, detail=False)
    fail = _config("amount", pre_scan={"on_findings": "fail"})
    assert check_unmasked_columns(fail, core).status == "failed"
    entry = {
        "table": "t",
        "column": "amount",
        "detector_id": "us_zip",
        "source": "regex",
        "strategy": "passthrough",
    }
    confirmed = {**fail, "post_scan": {"dismissed": [entry]}}
    assert check_unmasked_columns(confirmed, core).status == "passed"
