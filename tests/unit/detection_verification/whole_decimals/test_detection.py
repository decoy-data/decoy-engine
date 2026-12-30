"""A column of whole decimals is judged like the column of whole numbers it is.

The detectors read its digits only when every non-empty cell of the column is whole. One cell
with a fraction keeps every cell as written. The answer belongs to the whole column, so a
reader that holds only a sample or a batch of it gives the same verdict.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from pathlib import Path
from random import Random
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import scan_set_to_dict, scan_sources
from decoy_engine.detection.detectors import detect_ssn
from decoy_engine.profile import LazySource
from decoy_engine.profile._pii import detect_pii_classes
from decoy_engine.profile._walk import walk_dataframe
from decoy_engine.profiling import distribution_snapshot_document, profile_columns, starter_config
from decoy_engine.profiling._scan_text_checks import decimal_columns
from decoy_engine.profiling._value_redaction import REDACTED_COLUMNS_KEY
from decoy_engine.verification import check_unmasked_columns, run_post_mask
from decoy_engine.verification.postmask._column_facts import column_facts
from decoy_engine.verification.postmask._kept import KeptRows, _survivor, rows_of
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
        "redact",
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
    found = decimal_columns("t", {"type": "s3"}, table.schema, table.to_pandas(), reached_end=False)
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


def test_the_spelling_a_context_gives_a_zero_changes_nothing() -> None:
    cells = [Decimal(f"{v}.0000000000") for v in _SSNS] + [Decimal("0E-10")]
    with localcontext() as context:
        context.capitals = 0
        assert detect_ssn(pd.Series(cells, name="ssn"), "ssn") is not None


def _one_cent_after(rows: int) -> list[Any]:
    """Whole SSN-shaped amounts, with cents only after the first `rows`."""
    return [*_SSNS[:rows], *[f"{v}.37" for v in _SSNS[rows:]]]


def test_a_sample_that_the_profiler_takes_keeps_the_answer_of_the_column() -> None:
    cap = ROWS - 1
    taken = set(pd.Series(range(ROWS)).sample(n=cap, random_state=42))
    (left_out,) = set(range(ROWS)) - taken
    cells: list[Any] = list(_SSNS)
    cells[left_out] = "1.37"
    frame = pa.table({"custno": _column(cells, 22, 2)}).to_pandas()
    profile = profile_columns(frame, "t", sample_strategy="head", sample_row_cap=cap)
    assert profile.fields[0].detector_matches == []


def test_a_bounded_frame_of_a_longer_source_proves_nothing() -> None:
    frame = pa.table({"custno": _column(_SSNS, 22, 2)}).to_pandas()
    options: dict[str, Any] = {
        "table_name": "t",
        "declared_pk_cols": frozenset(),
        "fk_specs": {},
        "sample_rows": None,
        "rng": Random(1),
        "run_pii_detection": True,
    }
    whole = walk_dataframe(frame, **options)
    part = walk_dataframe(frame, total_row_count=10 * ROWS, **options)
    assert whole.columns[0].pii_class is not None
    assert part.columns[0].pii_class is None


@pytest.mark.parametrize("cents", [False, True])
def test_a_capped_snapshot_keeps_the_answer_of_the_column(cents: bool) -> None:
    values: list[Any] = [_SSNS[i % 5] for i in range(100)]
    values += [f"{_SSNS[0]}.37" if cents else _SSNS[0]] * 100
    frame = pa.table({"amount": _column(values, 22, 2)}).to_pandas()
    doc = distribution_snapshot_document(frame, profile_row_cap=100)
    assert ("amount" in doc[REDACTED_COLUMNS_KEY]) is not cents


@pytest.mark.parametrize("resident", [True, False], ids=["resident", "batched"])
@pytest.mark.parametrize("cents", [False, True])
def test_a_when_split_keeps_the_answer_of_the_column(
    tmp_path: Path, cents: bool, resident: bool
) -> None:
    """The mask did not fire on the replaced rows. They are whole; the kept rows hold the cents."""
    values: list[Any] = [*_SSNS, *[f"{v}.37" if cents else v for v in _SSNS]]
    kept = pd.Series(range(2 * ROWS)).ge(ROWS).to_numpy()
    table = pa.table({"custno": _column(values, 22, 2), "flag": pa.array((~kept).astype(int))})
    rule = {"name": "custno", "strategy": "redact", "when": "flag == 1"}
    config = {
        "version": 2,
        "tables": [{"name": "t", "columns": [rule, {"name": "flag", "strategy": "passthrough"}]}],
        "post_scan": {"integrity": True},
    }
    rows = KeptRows.of(kept, kept)
    if resident:
        frame = table.to_pandas()
        report = run_post_mask(
            {"t": frame}, {"t": frame.copy()}, config=config, _kept={("t", "custno"): rows}
        )
        fails = [r for r in report["residual_pii"] if r["severity"] == "fail"]
        assert bool(fails) is not cents
    else:
        source = from_table("t", table)
        part = rows_of(source, "custno", ~kept)
        facts = column_facts(None, part, ["custno"], scratch=tmp_path, memory_limit="256MB")
        assert bool(facts["custno"].detectors) is not cents


@pytest.mark.parametrize("scale", [0, 2])
def test_an_all_empty_sample_leaves_the_answer_to_the_file(tmp_path: Path, scale: int) -> None:
    late = [None] * 100 + _SSNS[100:]
    source = _source(tmp_path, "custno", _column(late, 22, scale))
    sampled = scan_sources({"t": source}, sample_rows=100).tables[0].decimal_columns
    whole = scan_sources({"t": source}, sample_rows=None).tables[0].decimal_columns
    assert sampled["custno"][:3] == whole["custno"][:3] == (22, scale, True)


@pytest.mark.parametrize("scale", [0, 2])
def test_an_all_empty_file_holds_no_whole_number(tmp_path: Path, scale: int) -> None:
    source = _source(tmp_path, "custno", _column([None] * ROWS, 22, scale))
    found = scan_sources({"t": source}, sample_rows=100).tables[0].decimal_columns
    assert found["custno"][2] is False


def test_the_second_read_is_bounded_and_names_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, dict[str, Any]]] = []
    opened = LazySource.open_batches

    def spy(self: LazySource, batch_rows: int, **options: Any) -> Any:
        seen.append((self.field_key, options))
        return opened(self, batch_rows, **options)

    monkeypatch.setattr(LazySource, "open_batches", spy)
    source = _source(tmp_path, "custno", _column(_SSNS, 22, 2))
    scan_sources({"people": source}, sample_rows=100)
    ((field_key, options),) = [s for s in seen if s[1].get("columns") == ["custno"]]
    assert field_key == "sources.people.path"
    assert options["pre_buffer"] is False
    assert options["buffer_size"] > 0


@pytest.mark.parametrize("rule", ["kept_rows", "no_rule"])
def test_the_dismissal_the_changelog_describes_is_the_one_that_counts(
    tmp_path: Path, rule: str
) -> None:
    source = _source(tmp_path, "custno", _column(_SSNS, 22, 2))
    core = scan_set_to_dict(scan_sources({"t": source}), detail=False)
    columns = (
        [] if rule == "no_rule" else [{"name": "custno", "strategy": "hash", "when": "custno > 0"}]
    )
    config = {
        "version": 2,
        "tables": [{"name": "t", "columns": columns}],
        "pre_scan": {"on_findings": "fail"},
    }
    (finding,) = check_unmasked_columns(config, core).findings
    expected = None if rule == "no_rule" else "passthrough"
    assert finding.confirm_strategy == expected
    entry = {"table": "t", "column": "custno", "detector_id": "ssn", "source": "regex"}
    if expected:
        entry["strategy"] = expected
    confirmed = {**config, "post_scan": {"dismissed": [entry]}}
    assert check_unmasked_columns(confirmed, core).status == "passed"


def test_cells_of_different_places_are_one_column() -> None:
    cells = [Decimal(f"{v}" if i % 2 else f"{v}.0000") for i, v in enumerate(_SSNS)]
    assert detect_ssn(pd.Series(cells, name="custno"), "custno") is not None


@pytest.mark.parametrize("cell", ["1" + "0" * 40, "0." + "0" * 39 + "1"], ids=["digits", "places"])
def test_a_value_no_declared_type_holds_leaves_the_column_as_written(cell: str) -> None:
    cells = [Decimal(f"{v}.00") for v in _SSNS] + [Decimal(cell)]
    assert detect_ssn(pd.Series(cells, name="custno"), "custno") is None
