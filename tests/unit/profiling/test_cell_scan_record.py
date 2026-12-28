"""The cell counts of a scan: what `scan_sources` reports and what the record holds."""

from __future__ import annotations

import copy
import datetime
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pydantic import ValidationError

from decoy_engine import profile as profile_sources
from decoy_engine import records, scan_set_to_dict, scan_sources
from decoy_engine.profiling import (
    ScanSetCore,
    ScanSetCoreRead,
    diff_scan_documents,
    read_scan_set,
    scan_diff_to_dict,
)
from tests.unit.records._helpers import PRODUCER, T0, make, raw_of

_SSN = "219-09-9999"
_MAIL = "qzvk.wxj@bvkq.org"
_NOTES = ["all fine", f"SSN {_SSN}", "", f"{_MAIL} and {_SSN}", "nothing", f"later {_MAIL}"]
_NOTES_SCAN = {
    "cells_checked": 5,
    "cells_hit": 3,
    "detectors": [{"detector_id": "email", "cells": 2}, {"detector_id": "ssn", "cells": 2}],
}


def _csv(tmp_path: Path, columns: dict[str, list[Any]], *, header: bool = True) -> dict[str, Any]:
    path = tmp_path / "t.csv"
    pd.DataFrame(columns).to_csv(path, index=False, header=header)
    return {"type": "file", "format": "csv", "path": str(path), "has_header": header}


def _parquet(tmp_path: Path, columns: dict[str, pa.Array]) -> dict[str, Any]:
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table(columns), path)
    return {"type": "file", "format": "parquet", "path": str(path)}


def _doc(source: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return scan_set_to_dict(scan_sources({"t": source}, **kw), detail=False)


def _cells(doc: dict[str, Any]) -> dict[str, Any]:
    return {f["name"]: f["cell_scan"] for f in doc["tables"][0]["fields"]}


def test_a_text_column_reports_its_cells(tmp_path: Path) -> None:
    notes = [n or "-" for n in _NOTES]
    source = _csv(tmp_path, {"id": list(range(6)), "notes": notes})
    scan = scan_sources({"t": source})
    assert scan.tables[0].cell_scans["notes"].cells_hit == 3
    expected = {**_NOTES_SCAN, "cells_checked": 6}
    assert _cells(scan_set_to_dict(scan, detail=False)) == {"id": None, "notes": expected}


def test_a_text_column_with_empty_cells_is_checked(tmp_path: Path) -> None:
    source = _csv(tmp_path, {"id": list(range(6)), "notes": _NOTES})
    assert _cells(_doc(source))["notes"] == _NOTES_SCAN


def test_a_text_column_that_parses_partly_as_numbers_is_checked(tmp_path: Path) -> None:
    # A large CSV is parsed in chunks, so digits early in a text column arrive as numbers.
    # The wide table makes a parser chunk small.
    values = [str(i) for i in range(40_000)] + [f"SSN {_SSN}"]
    columns = {"ref": values} | {f"n{i}": [1] * len(values) for i in range(63)}
    doc = _doc(_csv(tmp_path, columns), sample_rows=None)
    assert doc["tables"][0]["fields"][0]["dtype"] == "mixed"
    assert _cells(doc)["ref"] == {
        "cells_checked": 40_001,
        "cells_hit": 1,
        "detectors": [{"detector_id": "ssn", "cells": 1}],
    }


@pytest.mark.parametrize("sample", [None, 3], ids=["all", "head"])
def test_a_number_column_with_an_empty_cell_is_not_checked(
    tmp_path: Path, sample: int | None
) -> None:
    # The scan reads these columns again as written; that text does not make them text columns.
    columns = {
        "card": ["4111111111111111", "", "4111111111111111"],
        "amount": ["1.50", "", "2.25"],
        "exported": ["4111111111111111.0", "", "5555555555554444.0"],
        "note": [_MAIL, "", "x"],
    }
    cells = _cells(_doc(_csv(tmp_path, columns), sample_rows=sample))
    assert [name for name, scan in cells.items() if scan] == ["note"]
    assert cells["note"]["cells_checked"] == 2


def test_a_number_chunk_of_a_text_column_is_counted_as_written(tmp_path: Path) -> None:
    # The wide table makes a parser chunk small. Money written with two decimals is no card,
    # though the parser holds it as the whole number.
    values = ["4111111111111111.00", "4111111111111111"] + ["7.00"] * 40_000 + ["a@b.co"]
    columns = {"ref": values} | {f"n{i}": [1] * len(values) for i in range(63)}
    doc = _doc(_csv(tmp_path, columns), sample_rows=None)
    assert doc["tables"][0]["fields"][0]["dtype"] == "mixed"
    assert _cells(doc)["ref"] == {
        "cells_checked": len(values),
        "cells_hit": 2,
        "detectors": [{"detector_id": "email", "cells": 1}, {"detector_id": "pan", "cells": 1}],
    }


def test_columns_that_hold_no_text_are_not_checked(tmp_path: Path) -> None:
    day = datetime.date(2024, 1, 2)
    columns = {
        "number": pa.array([4111111111111111, None]),
        "real": pa.array([1.5, None]),
        "flag": pa.array([True, None]),
        "day": pa.array([day, None]),
        "moment": pa.array([datetime.datetime(2024, 1, 2, 3), None]),
        "blob": pa.array([_MAIL.encode(), None], pa.binary()),
        "empty": pa.array([None, None], pa.string()),
        "text": pa.array([_MAIL, None]),
        "coded": pa.array([_MAIL, None]).dictionary_encode(),
    }
    cells = _cells(_doc(_parquet(tmp_path, columns)))
    one = {"cells_checked": 1, "cells_hit": 1, "detectors": [{"detector_id": "email", "cells": 1}]}
    assert {name: scan for name, scan in cells.items() if scan} == {"text": one, "coded": one}


@pytest.mark.parametrize(
    ("kw", "checked", "hit"),
    [({"sample_rows": 3}, 3, 1), ({"sample_rows": None}, 10, 2), ({"strategy": "full"}, 10, 2)],
    ids=["head", "all", "full"],
)
def test_the_counts_cover_the_rows_the_scan_read(
    tmp_path: Path, kw: dict[str, Any], checked: int, hit: int
) -> None:
    values = ["x"] * 10
    values[1] = values[8] = _SSN
    scan = _cells(_doc(_csv(tmp_path, {"c": values}), **kw))["c"]
    assert (scan["cells_checked"], scan["cells_hit"]) == (checked, hit)


def test_a_random_sample_counts_the_sampled_rows(tmp_path: Path) -> None:
    source = _csv(tmp_path, {"c": [_SSN, "x"] * 50})
    scan = _cells(_doc(source, sample_rows=20, strategy="random"))["c"]
    assert scan["cells_checked"] == 20
    assert 0 < scan["cells_hit"] < 20


def test_counts_sit_under_the_column_names_the_record_writes(tmp_path: Path) -> None:
    headerless = _csv(tmp_path, {"a": [1], "b": [_SSN]}, header=False)
    named = {**headerless, "column_names": ["number", "note"]}
    assert [n for n, scan in _cells(_doc(named)).items() if scan] == ["note"]
    suspect = _csv(tmp_path, {_MAIL: [_SSN, "x"], "987-65-4321": ["y", "z"]})
    cells = _cells(_doc(suspect))
    assert list(cells) == ["c0", "c1"]
    assert cells["c0"]["cells_hit"] == 1 and cells["c1"]["cells_hit"] == 0


def test_each_table_has_its_own_counts(tmp_path: Path) -> None:
    for name, value in (("a", _SSN), ("b", "x")):
        (tmp_path / f"{name}.csv").write_text(f"c\n{value}\n")
    sources = {
        n: {"type": "file", "format": "csv", "path": str(tmp_path / f"{n}.csv"), "has_header": True}
        for n in ("a", "b")
    }
    doc = scan_set_to_dict(scan_sources(sources), detail=False)
    assert [t["fields"][0]["cell_scan"]["cells_hit"] for t in doc["tables"]] == [1, 0]


def test_no_cell_text_reaches_the_record_or_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        doc = _doc(_csv(tmp_path, {"notes": _NOTES}))
    for table in doc["tables"]:
        del table["descriptor"]
    del doc["scanned_at"]
    shown = json.dumps(doc) + caplog.text.replace(str(tmp_path), "")
    pieces = {v[i : i + 4] for v in (_SSN, _MAIL) for i in range(len(v) - 3)}
    assert not sorted(p for p in pieces if p in shown)


def test_cell_hits_change_no_column_decision(tmp_path: Path) -> None:
    before = _doc(_csv(tmp_path, {"notes": ["a", "b", "c", "d"]}))
    after = _doc(_csv(tmp_path, {"notes": ["a", f"SSN {_SSN}", "c", "d"]}))
    old, new = before["tables"][0]["fields"][0], after["tables"][0]["fields"][0]
    assert new["cell_scan"]["cells_hit"] == 1
    assert {**old, "cell_scan": None} == {**new, "cell_scan": None}
    assert not diff_scan_documents(before, after).drift


def _record_doc(tmp_path: Path) -> dict[str, Any]:
    return _doc(_csv(tmp_path, {"notes": _NOTES}))


def _without_cells(doc: dict[str, Any]) -> dict[str, Any]:
    """The document as a writer without cell counts produced it."""
    old = copy.deepcopy(doc)
    for table in old["tables"]:
        for field in table["fields"]:
            del field["cell_scan"]
    return old


def test_a_record_without_cell_counts_loads_shows_and_diffs(tmp_path: Path) -> None:
    doc = _record_doc(tmp_path)
    old = _without_cells(doc)
    assert read_scan_set(old)["tables"][0]["fields"][0]["cell_scan"] is None
    stored = raw_of(make("scan-set", old, labels={}))
    assert records.decode(json.dumps(stored).encode()).raw["payload"] == stored["payload"]
    for pair in ((old, doc), (doc, old)):
        diff = diff_scan_documents(read_scan_set(pair[0]), read_scan_set(pair[1]))
        assert scan_diff_to_dict(diff)["drift"] is False


def test_a_default_export_keeps_the_cell_counts(tmp_path: Path) -> None:
    stored = raw_of(make("scan-set", _record_doc(tmp_path), labels={}))
    lines = list(records.export_lines([stored], producer=PRODUCER, exported_at=T0))
    header, item = list(records.read_export(lines))
    assert header.withheld_records == ()
    assert item.record.raw["payload"]["tables"][0]["fields"][0]["cell_scan"] == _NOTES_SCAN


def test_a_reader_ignores_members_a_later_writer_adds(tmp_path: Path) -> None:
    doc = _record_doc(tmp_path)
    scan = doc["tables"][0]["fields"][0]["cell_scan"]
    scan["later"] = 1
    scan["detectors"][0]["later"] = 1
    read = read_scan_set(doc)["tables"][0]["fields"][0]["cell_scan"]
    assert read == _NOTES_SCAN
    with pytest.raises(ValidationError):
        ScanSetCore.model_validate(doc)


def _hit(cells: int) -> list[dict[str, Any]]:
    return [{"detector_id": "ssn", "cells": cells}]


@pytest.mark.parametrize(
    "cell_scan",
    [
        {"cells_checked": 2, "cells_hit": 3, "detectors": _hit(3)},
        {"cells_checked": 5, "cells_hit": 1, "detectors": _hit(2)},
        {"cells_checked": 5, "cells_hit": 2, "detectors": _hit(1)},
        {"cells_checked": 5, "cells_hit": 1, "detectors": []},
        {"cells_checked": -1, "cells_hit": 0, "detectors": []},
        {"cells_checked": 5, "cells_hit": -1, "detectors": []},
        {"cells_checked": 5, "cells_hit": 1, "detectors": _hit(1) + _hit(1) + _hit(-1)},
        {"cells_checked": 7, "cells_hit": 0, "detectors": []},
        {"cells_checked": 5, "cells_hit": 0, "detectors": [], "cells": ["x"]},
    ],
    ids=[
        "hit-over-checked",
        "kind-over-hit",
        "hit-over-kinds",
        "hit-without-kind",
        "negative-checked",
        "negative-hit",
        "negative-kind",
        "checked-over-rows",
        "unknown-member",
    ],
)
def test_the_write_model_refuses_impossible_counts(
    tmp_path: Path, cell_scan: dict[str, Any]
) -> None:
    doc = _record_doc(tmp_path)
    ScanSetCore.model_validate(doc)
    assert doc["tables"][0]["fields"][0]["cell_scan"] == _NOTES_SCAN
    doc["tables"][0]["fields"][0]["cell_scan"] = cell_scan
    with pytest.raises(ValidationError):
        ScanSetCore.model_validate(doc)


def test_the_read_model_accepts_counts_the_writer_refuses(tmp_path: Path) -> None:
    doc = _record_doc(tmp_path)
    doc["tables"][0]["fields"][0]["cell_scan"]["cells_hit"] = 99
    assert ScanSetCoreRead.model_validate(doc).tables[0].fields[0].cell_scan.cells_hit == 99


_BAD = b"\xff " + _SSN.encode()


def _objects(*cells: Any) -> pd.DataFrame:
    return pd.DataFrame({"c": pd.Series(cells, dtype=object)})


def _named(*names: Any) -> pd.DataFrame:
    return pd.DataFrame([[_SSN, "x"]], columns=pd.Index(names, tupleize_cols=False))


# A frame a source can hand the scan, and what comes of it: the counts by column, or the class
# that refuses the scan. A frame that is refused was refused before the counts existed.
_FRAMES: dict[str, tuple[pd.DataFrame, dict[str, int] | str]] = {
    "bytes-not-utf8": (_objects("a", _BAD, _SSN), "UnreadableCellError"),
    "bytearray-not-utf8": (_objects("a", bytearray(_BAD)), "UnreadableCellError"),
    "memoryview-not-utf8": (_objects("a", memoryview(_BAD)), "UnreadableCellError"),
    "rare-bytes-not-utf8": (_objects(*["a"] * 50, _BAD), "UnreadableCellError"),
    "one-name-twice": (_named("c", "c"), "TransformError"),
    "names-equal-as-text": (_named(1, "1"), "TransformError"),
    "number-names": (_named(0, 1), {"0": 1, "1": 0}),
    "tuple-names": (_named((1, 2), 3), {"(1, 2)": 1, "3": 0}),
    "bool-names": (_named(True, False), {"True": 1, "False": 0}),
    "nan-name": (_named(float("nan"), "b"), {"nan": 1, "b": 0}),
    "multi-level-names": (
        pd.DataFrame([[_SSN, "x"]], columns=pd.MultiIndex.from_tuples([("a", "x"), ("a", "y")])),
        {"('a', 'x')": 1, "('a', 'y')": 0},
    ),
}


@pytest.mark.parametrize(("frame", "outcome"), _FRAMES.values(), ids=_FRAMES.keys())
def test_the_counts_refuse_no_frame_and_name_each_column_as_text(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    frame: pd.DataFrame,
    outcome: dict[str, int] | str,
) -> None:
    class Source:
        def to_frame(self) -> pd.DataFrame:
            return frame

    monkeypatch.setattr(profile_sources, "build_declared_source", lambda *_: Source())
    source = {"type": "file", "format": "parquet", "path": "unread.parquet"}
    with caplog.at_level(logging.DEBUG):
        if isinstance(outcome, str):
            with pytest.raises(Exception) as refused:
                scan_sources({"t": source}, sample_rows=None)
            error = refused.value
            assert getattr(error, "cause_class", type(error).__name__) == outcome
            assert error.__cause__ is None and error.__context__ is None
            assert _SSN not in f"{error!r} {error} {caplog.text}"
        else:
            doc = _doc(source, sample_rows=None)
            assert {n: scan["cells_hit"] for n, scan in _cells(doc).items()} == outcome
            assert _SSN not in json.dumps(doc) + caplog.text
