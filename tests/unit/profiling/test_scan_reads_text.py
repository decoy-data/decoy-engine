"""A CSV scan shows the detectors each number as the file writes it.

pandas reads `078291952` as an integer and a column with an empty cell as decimals. The scan reads
the number columns a second time as text: the detectors get that text, and a decimal column whose
filled cells are all written as whole numbers is an `integer` column with exact counts. All values
are made up.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine.execution import ExecutionError
from decoy_engine.profiling import (
    diff_scan_documents,
    scan_set_to_dict,
    scan_sources,
    starter_config,
)
from decoy_engine.profiling import scan_set as scan_module
from decoy_engine.profiling.types import FieldStats

ROWS = 400
MODES: list[dict[str, Any]] = [
    {"sample_rows": 300},
    {"sample_rows": None},
    {"sample_rows": 300, "strategy": "random"},
    {"strategy": "random"},
]
IDS = ["head", "whole", "random sample", "random, all rows"]


def _luhn(body: str) -> str:
    total = 0
    for i, c in enumerate(reversed(body)):
        d = int(c) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return body + str(-total % 10)


def _columns() -> dict[str, list[str]]:
    r = random.Random(5)
    n = range(ROWS)
    return {
        "ssn": [f"{r.randint(101, 665)}{r.randint(10, 99)}{r.randint(1000, 9999)}" for _ in n],
        "phone": [f"{r.randint(201, 899)}{r.randint(200, 999)}{r.randint(1000, 9999)}" for _ in n],
        "card_number": [_luhn("4" + "".join(r.choices("0123456789", k=14))) for _ in n],
        "npi": [_luhn(f"808401{r.randint(10**7, 10**8 - 1)}")[5:] for _ in n],
        "zip": [str(r.randint(10000, 99999)) for _ in n],
        "mrn": [str(1234567 + 13 * i) for i in n],
        "cvv": [str(r.randint(100, 999)) for _ in n],
        "customer_id": [str(100000 + 7 * i) for i in n],
        "birth_date": [
            f"{r.randint(1940, 2010)}{r.randint(1, 12):02}{r.randint(1, 28):02}" for _ in n
        ],
        "big_number": [str(2**53 + 1 + 2 * i) for i in n],
        "delta": [str(-(2**53) - 1 - 2 * i) for i in n],
        "visits": [str(1 + i % 9) for i in n],
        "price": [f"{r.randint(1, 99)}.{r.randint(10, 99)}" for _ in n],
        "price_whole": [f"{r.randint(10000, 99999)}.00" for _ in n],
        "balance": [f"{r.randint(2125550000, 2125559999)}.00" for _ in n],
    }


COLUMNS = _columns()
FOUND = {
    "ssn": "ssn",
    "phone": "us_phone",
    "card_number": "pan",
    "npi": "npi",
    "zip": "us_zip",
    "mrn": "mrn",
    "cvv": "cvv",
    "birth_date": "iso_date",
}
AMOUNTS = ["price", "price_whole", "balance"]


def _source(root: Path, name: str, columns: dict[str, list[str]]) -> dict[str, dict[str, Any]]:
    path = root / f"{name}.csv"
    rows = zip(*columns.values(), strict=True)
    path.write_text("\n".join([",".join(columns), *(",".join(r) for r in rows)]) + "\n")
    return {name: {"type": "file", "format": "csv", "path": str(path), "has_header": True}}


def _fields(root: Path, columns: dict[str, list[str]], **mode: Any) -> dict[str, FieldStats]:
    scan = scan_sources(_source(root, "t", columns), **mode)
    return {f.name: f for f in scan.tables[0].profile.fields}


def _one(root: Path, column: str, cells: list[str], **mode: Any) -> FieldStats:
    return _fields(root, {"row": ["r"] * len(cells), column: cells}, **mode)[column]


def _ids(field: FieldStats) -> list[str]:
    return [m.detector_id for m in field.detector_matches or []]


def _holed(cells: list[str]) -> list[str]:
    return [*cells[:7], "", *cells[8:]]


@pytest.mark.parametrize("mode", MODES, ids=IDS)
def test_one_empty_cell_moves_no_type_kind_or_rule(tmp_path: Path, mode: dict[str, Any]) -> None:
    full = _source(tmp_path, "full", COLUMNS)
    holed = _source(tmp_path, "holed", {c: _holed(v) for c, v in COLUMNS.items()})
    a = scan_sources(full, **mode)
    b = scan_sources(holed, **mode)
    for x, y in zip(a.tables[0].profile.fields, b.tables[0].profile.fields, strict=True):
        assert (x.name, x.inferred_type) == (y.name, y.inferred_type)
        assert _ids(x) == _ids(y), x.name
        assert x.format_pattern == y.format_pattern, x.name
        assert x.inferred_type == ("float" if x.name in AMOUNTS else "integer"), x.name
    found = {f.name: _ids(f) for f in b.tables[0].profile.fields}
    assert {c: k for c, k in FOUND.items() if k not in found[c]} == {}
    assert {c: found[c] for c in AMOUNTS} == {c: [] for c in AMOUNTS}
    one, two = starter_config(a), starter_config(b)
    assert one.config["tables"][0]["columns"] == two.config["tables"][0]["columns"]
    assert {c: n.short for (_, c), n in one.reasons.items()} == {
        c: n.short for (_, c), n in two.reasons.items()
    }


def test_a_random_sample_without_the_empty_cell_is_still_an_integer_column(tmp_path: Path) -> None:
    cells = [str(100000 + i) for i in range(2_000)]
    cells[3] = ""
    field = _one(tmp_path, "customer_ref", cells, sample_rows=50, strategy="random")
    assert field.null_count == 0, "the sample was meant to miss the empty cell"
    assert (field.inferred_type, field.distinct_count) == ("integer", 50)


@pytest.mark.parametrize("mode", MODES, ids=IDS)
def test_the_text_belongs_to_the_sampled_rows(tmp_path: Path, mode: dict[str, Any]) -> None:
    # A row's text is a function of its position, so text of another row changes the count.
    cells = [f"0{10_000_000 + i}" if i % 2 else str(500_000_000 + i) for i in range(ROWS)]
    seen: dict[str, Any] = {}
    real = scan_module.profile_columns

    def spy(frame: pd.DataFrame, *args: Any, **kwargs: Any) -> Any:
        seen.update(frame=frame, text=kwargs["text"])
        return real(frame, *args, **kwargs)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(scan_module, "profile_columns", spy)
        _one(tmp_path, "code", cells, **mode)
    assert len(seen["text"]) == len(seen["frame"])
    assert seen["text"]["code"].astype("int64").tolist() == seen["frame"]["code"].tolist()


@pytest.mark.parametrize("mode", MODES, ids=IDS)
@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize(
    ("column", "kind", "pattern"),
    [
        ("ssn", "ssn", "0{:02}{:02}{:04}"),
        ("zip", "us_zip", "0{:02}{:02}"),
        ("cvv", "cvv", "0{:02}"),
    ],
)
def test_values_that_start_with_a_zero_are_found(
    tmp_path: Path, column: str, kind: str, pattern: str, empty: bool, mode: dict[str, Any]
) -> None:
    cells = [pattern.format(10 + i % 89, 11 + i % 88, 1000 + i) for i in range(ROWS)]
    field = _one(tmp_path, column, _holed(cells) if empty else cells, **mode)
    assert kind in _ids(field)
    assert next(m for m in field.detector_matches if m.detector_id == kind).match_rate == 1.0
    assert field.inferred_type == "integer"


def test_counts_over_two_to_the_53_are_exact(tmp_path: Path) -> None:
    for name in ("big_number", "delta"):
        field = _one(tmp_path, name, _holed(COLUMNS[name]))
        assert (field.distinct_count, field.null_count) == (ROWS - 1, 1)
        numbers = [int(v) for v in _holed(COLUMNS[name]) if v]
        assert (field.min_value, field.max_value) == (str(min(numbers)), str(max(numbers)))


@pytest.mark.parametrize(
    ("cells", "inferred", "distinct"),
    [
        (["5", "", "7"], "integer", 2),
        (["-5", "", "+7"], "integer", 2),
        (["007", "", "7"], "integer", 1),
        (["12.50", "", "7"], "float", 2),
        (["30387.00", "", "7"], "float", 2),
        (["1e9", "", "7"], "float", 2),
        (["inf", "", "7"], "float", 2),
        (["nan", "", "7"], "integer", 1),
        (["", "", ""], "float", 0),
        (["9223372036854775807", "", "-9223372036854775808"], "integer", 2),
    ],
)
def test_the_type_follows_the_written_form(
    tmp_path: Path, cells: list[str], inferred: str, distinct: int
) -> None:
    field = _one(tmp_path, "n", cells)
    assert (field.inferred_type, field.distinct_count) == (inferred, distinct)


def test_amounts_written_with_two_places_stay_amounts(tmp_path: Path) -> None:
    cells = [f"{2125550100 + i}.00" for i in range(ROWS)]
    ssn_like = [f"{123456789 + i}.00" for i in range(ROWS)]
    for column, values in (("amount", cells), ("balance", ssn_like), ("total", _holed(cells))):
        field = _one(tmp_path, column, values)
        assert (_ids(field), field.inferred_type, field.pii_score) == ([], "float", 0.0)


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("column", ["ssn", "phone", "card_number", "npi", "zip", "mrn"])
def test_a_file_exported_with_point_zero_names_the_same_kind(
    tmp_path: Path, column: str, empty: bool
) -> None:
    exported = [f"{v}.0" for v in COLUMNS[column]]
    if empty:
        exported[7] = ""
    plain = scan_sources(_source(tmp_path, "t", {column: COLUMNS[column]}))
    scan = scan_sources(_source(tmp_path, "t", {column: exported}))
    assert FOUND[column] in _ids(scan.tables[0].profile.fields[0])
    assert starter_config(scan).config["tables"] == starter_config(plain).config["tables"]


def test_mixed_writing_counts_only_the_cells_written_as_whole_numbers(tmp_path: Path) -> None:
    def amounts(whole: int) -> list[str]:
        return [f"{2125550100 + i}" + ("" if i < whole else ".50") for i in range(100)]

    assert _ids(_one(tmp_path, "amount", amounts(49))) == []
    assert _ids(_one(tmp_path, "amount", amounts(50))) == ["us_phone"]


def test_a_headerless_file_and_another_delimiter_read_alike(tmp_path: Path) -> None:
    ssns = [f"0{10 + i % 89}{11 + i % 88}{1000 + i}" for i in range(50)]
    path = tmp_path / "h.csv"
    path.write_text("".join(f"r{i};{s}\n" for i, s in enumerate(_holed(ssns))))
    source = {
        **{"type": "file", "format": "csv", "path": str(path), "delimiter": ";"},
        **{"has_header": False, "column_names": ["row", "ssn"]},
    }
    for mode in MODES:
        field = scan_sources({"t": source}, **mode).tables[0].profile.fields[1]
        assert (field.inferred_type, "ssn" in _ids(field)) == ("integer", True)


class _Models:
    """Stands in for the loaded model detectors and keeps the frame they are given."""

    frame: pd.DataFrame

    def run(self, frame: pd.DataFrame, table: str, position: int) -> dict[str, Any]:
        self.frame = frame
        return {}


def _implicit_index(root: Path, cells: list[str]) -> dict[str, dict[str, Any]]:
    """A file with one more field per record than the header: pandas takes the first as the index."""
    path = root / "x.csv"
    path.write_text(
        "note,zip,visits\n" + "".join(f"row{i},n{i},{c},{i % 9}\n" for i, c in enumerate(cells))
    )
    return {"t": {"type": "file", "format": "csv", "path": str(path), "has_header": True}}


@pytest.mark.parametrize("mode", [*MODES, {"sample_rows": 32, "strategy": "random"}])
def test_an_extra_field_per_record_pairs_both_reads_by_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any]
) -> None:
    models = _Models()
    monkeypatch.setattr(scan_module, "load_pre_scan", lambda *_: (models, scan_module.REGEX_ONLY))
    cells = [f"0{1000 + i}" for i in range(ROWS)]
    seen: dict[str, Any] = {}
    real = scan_module.profile_columns

    def spy(frame: pd.DataFrame, *args: Any, **kwargs: Any) -> Any:
        seen.update(frame=frame, text=kwargs["text"])
        return real(frame, *args, **kwargs)

    monkeypatch.setattr(scan_module, "profile_columns", spy)
    field = scan_sources(_implicit_index(tmp_path, cells), **mode).tables[0].profile.fields[1]
    assert (field.name, "us_zip" in _ids(field)) == ("zip", True)
    assert seen["text"]["zip"].astype("int64").tolist() == seen["frame"]["zip"].tolist()
    assert set(models.frame["zip"]) <= set(cells)


@pytest.mark.parametrize("mode", MODES, ids=IDS)
def test_a_text_read_with_empty_cells_for_read_numbers_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any]
) -> None:
    real = scan_module._text_frames

    def emptied(*args: Any, **kwargs: Any) -> Any:
        for frame in real(*args, **kwargs):
            yield frame.assign(ssn=None)

    monkeypatch.setattr(scan_module, "_text_frames", emptied)
    with pytest.raises(ExecutionError) as info:
        scan_sources(_source(tmp_path, "t", {"ssn": COLUMNS["ssn"]}), **mode)
    assert info.value.code == "lazy_source_changed"


def _mixed_frame(monkeypatch: pytest.MonkeyPatch, cells: list[Any]) -> None:
    """Make the typed read return `cells`, as pandas does for a large file whose parts differ."""
    from decoy_engine.profile import _readers

    typed = pd.DataFrame({"row": "r", "amount": pd.Series(cells, dtype=object)})
    monkeypatch.setattr(_readers.CsvFileSource, "to_frame", lambda _: typed.copy())
    monkeypatch.setattr(_readers.CsvFileSource, "sample_frame", lambda _, n: typed.head(n).copy())


@pytest.mark.parametrize("mode", MODES[1:], ids=IDS[1:])
@pytest.mark.parametrize(("suffix", "found"), [(".00", False), ("", True)])
def test_a_column_of_numbers_and_a_word_is_read_as_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any], suffix: str, found: bool
) -> None:
    models = _Models()
    monkeypatch.setattr(scan_module, "load_pre_scan", lambda *_: (models, scan_module.REGEX_ONLY))
    written = [f"{30000 + i}{suffix}" for i in range(ROWS - 1)] + ["pending"]
    _mixed_frame(monkeypatch, [*(float(30000 + i) for i in range(ROWS - 1)), "pending"])
    field = _one(tmp_path, "amount", written, **mode)
    assert ("us_zip" in _ids(field)) is found
    assert set(models.frame["amount"]) <= set(written)


def test_a_column_name_that_is_a_python_word_is_converted(tmp_path: Path) -> None:
    for name in ("self", "text", "index"):
        assert _one(tmp_path, name, ["5", "", "7"]).inferred_type == "integer"


@pytest.mark.parametrize("mode", [MODES[1], MODES[2]], ids=[IDS[1], IDS[2]])
def test_a_large_file_is_read_in_pieces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any]
) -> None:
    monkeypatch.setattr(scan_module, "_LEADING_ZERO_CHUNK_ROWS", 37)
    fields = _fields(tmp_path, {c: _holed(v) for c, v in COLUMNS.items()}, **mode)
    assert {c for c, k in FOUND.items() if k not in _ids(fields[c])} == set()


@pytest.mark.parametrize("mode", MODES, ids=IDS)
def test_a_file_that_changes_between_the_reads_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any]
) -> None:
    source = _source(tmp_path, "t", {"ssn": COLUMNS["ssn"]})
    path = Path(source["t"]["path"])
    real = scan_module._text_frames

    def shrunk(*args: Any, **kwargs: Any) -> Any:
        path.write_text("ssn\n123456789\n")
        yield from real(*args, **kwargs)

    monkeypatch.setattr(scan_module, "_text_frames", shrunk)
    with pytest.raises(ExecutionError) as info:
        scan_sources(source, **mode)
    assert info.value.code == "lazy_source_changed"
    assert "123456789" not in str(info.value)


@pytest.mark.parametrize("mode", MODES, ids=IDS)
def test_the_model_detectors_read_a_leading_zero_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: dict[str, Any]
) -> None:
    models = _Models()
    monkeypatch.setattr(scan_module, "load_pre_scan", lambda *_: (models, scan_module.REGEX_ONLY))
    padded = [f"0{12345678 + i}" for i in range(ROWS)]
    columns = {"ssn": _holed(padded), "mrn": _holed(COLUMNS["mrn"]), "zip": COLUMNS["zip"]}
    _fields(tmp_path, {**columns, "price": COLUMNS["price"]}, **mode)
    shown = models.frame
    assert set(shown["ssn"].dropna()) <= set(padded)
    # A number with no leading zero reads the same from its type, so the models keep the type.
    assert [str(shown[c].dtype) for c in ("mrn", "zip", "price")] == ["Int64", "int64", "float64"]


def test_no_value_reaches_the_record_or_a_note(tmp_path: Path) -> None:
    columns = {"ssn": _holed([f"0{v[1:]}" for v in COLUMNS["ssn"]])}
    scan = scan_sources(_source(tmp_path, "t", columns))
    starter = starter_config(scan)
    text = json.dumps(scan_set_to_dict(scan, detail=False)) + repr(starter.notes)
    assert [v for v in columns["ssn"] if v and (v in text or v.lstrip("0") in text)] == []


def test_an_older_scan_of_the_same_file_can_be_compared(tmp_path: Path) -> None:
    """A scan record that calls the column `float` stays readable. The type is no drift; a kind
    that only the newer scan finds is."""
    source = _source(tmp_path, "t", {"visits": _holed(COLUMNS["visits"]), "ssn": COLUMNS["ssn"]})
    new = scan_set_to_dict(scan_sources(source), detail=False)
    old = json.loads(json.dumps(new))
    for field in old["tables"][0]["fields"]:
        field["dtype"] = "float"
    assert new["tables"][0]["fields"][0]["dtype"] == "integer"
    assert not diff_scan_documents(old, new).drift
    old["tables"][0]["fields"][1].update(pii_score=0.0, pii_candidate=False, detector_hits=[])
    assert diff_scan_documents(old, new).drift
